#!/config/midea-venv/bin/python
"""小爱语音 → DeepSeek LLM 意图解析 → 美的空调控制 + 音箱播报 (关键词匹配不上时的兜底层)

用法: midea-llm.py "<语音原文>"
支持: 开/关、温度、模式(制冷/除湿/制热/送风/自动)、风量(低/中/高/自动)、查询室内温度
- 执行后自己调用 HA API 让音箱播报结果 (text.xiaomi_lx06_51a0_play_text)
- stdout: 播报语句; 无关指令输出空串
- stderr: LLM_FAIL / MIDEA_ERR / SPEAK_FAIL ...
"""
import json, os, re, subprocess, sys, urllib.request, urllib.parse

MideaPy = '/config/midea/midea.py'
KEYFILE = '/config/.deepseek-key'
CREEDS = '/config/.ha-creds'
TOKENFILE = '/config/.ha-token'
HABASE = 'http://127.0.0.1:8123'
API = 'https://api.deepseek.com/chat/completions'
MODEL = 'deepseek-chat'
TARGETS = ['南卧', '北卧']
TIMEOUT = 30

SYSTEM_PROMPT = """你是智能家居空调语音指令解析器。把用户的中文语音指令解析成一个 JSON 对象，只输出 JSON，不要任何解释或 Markdown。
可用空调：南卧空调(target=南卧)、北卧空调(target=北卧)。用户没提房间名时默认 target=南卧。
JSON 结构：{"target":"南卧","power":true,"temp":24,"mode":"cool","fan":"high","query":null}
字段含义：
- target: 房间名，"南卧"或"北卧"。
- power: true=开机/打开/开启；false=关机/关闭。用户没提开关但提到了温度、模式或风量，视为要开机(true)。与空调无关则 null。
- temp: 温度数字(摄氏度)，没提为 null。常用合理值：好热时 24，好冷时 28。
- mode: 模式，取 auto/cool/dry/heat/fan 之一（自动/制冷/除湿/制热/送风），没提为 null。
- fan: 风量，取 auto/low/mid/high 之一（自动/低/中/高），没提为 null。
- query: 查询指令，"temp"表示问当前温度（如"多少度/几度/现在温度"），"humidity"表示问当前湿度（如"湿度多少/现在湿度"），不是查询则为 null。注意：问温度/湿度时 power/temp/mode/fan 都必须是 null。
映射示例：
- "南卧好热" → {"target":"南卧","power":true,"temp":24,"mode":null,"fan":null,"query":null}
- "南卧空调调到26度" → {"target":"南卧","power":true,"temp":26,"mode":null,"fan":null,"query":null}
- "北卧制冷28度" → {"target":"北卧","power":true,"temp":28,"mode":"cool","fan":null,"query":null}
- "把空调关了" → {"target":"南卧","power":false,"temp":null,"mode":null,"fan":null,"query":null}
- "南卧多少度" → {"target":"南卧","power":null,"temp":null,"mode":null,"fan":null,"query":"temp"}
- "南卧现在几度" → {"target":"南卧","power":null,"temp":null,"mode":null,"fan":null,"query":"temp"}
- "南卧湿度多少" → {"target":"南卧","power":null,"temp":null,"mode":null,"fan":null,"query":"humidity"}
- "现在湿度多少" → {"target":"南卧","power":null,"temp":null,"mode":null,"fan":null,"query":"humidity"}
- "南卧风量大点" → {"target":"南卧","power":true,"temp":null,"mode":null,"fan":"high","query":null}
- "南卧风量小点" → {"target":"南卧","power":true,"temp":null,"mode":null,"fan":"low","query":null}
- "风量自动" → {"target":"南卧","power":true,"temp":null,"mode":null,"fan":"auto","query":null}
- "南卧除湿" → {"target":"南卧","power":true,"temp":null,"mode":"dry","fan":null,"query":null}
- "聊聊天" → {"target":"南卧","power":null,"temp":null,"mode":null,"fan":null,"query":null}
只输出这个 JSON。"""

MODE_NAMES = {'auto': '自动', 'cool': '制冷', 'dry': '除湿', 'heat': '制热', 'fan': '送风'}
FAN_NAMES_CN = {'auto': '自动', 'low': '低', 'mid': '中', 'high': '高'}


def get_key():
    with open(KEYFILE, encoding='utf-8') as f:
        return f.read().strip()


def ask_llm(query):
    body = json.dumps({
        'model': MODEL,
        'messages': [{'role': 'system', 'content': SYSTEM_PROMPT},
                     {'role': 'user', 'content': query}],
        'temperature': 0,
        'response_format': {'type': 'json_object'},
    }).encode('utf-8')
    req = urllib.request.Request(API, data=body, headers={
        'Authorization': 'Bearer ' + get_key(),
        'Content-Type': 'application/json',
    })
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        data = json.loads(resp.read().decode('utf-8'))
    content = data['choices'][0]['message']['content']
    content = re.sub(r'^```[a-z]*\s*', '', content).strip()
    content = re.sub(r'\s*```$', '', content).strip()
    return json.loads(content)


def compose_reply(intent, target):
    power = intent.get('power')
    temp = intent.get('temp')
    mode = intent.get('mode')
    fan = intent.get('fan')
    if power is False:
        return '已为您关闭%s空调。' % target
    parts = []
    if power is True:
        parts.append('已为您打开%s空调' % target)
    if temp is not None:
        parts.append('温度调到%d度' % int(temp))
    if mode:
        parts.append(MODE_NAMES.get(mode, mode) + '模式')
    if fan:
        parts.append('风量调到' + FAN_NAMES_CN.get(fan, fan))
    if not parts:
        return ''
    return '，'.join(parts) + '。'


def run_midea(args):
    env = dict(os.environ, HOME='/config')
    return subprocess.run([sys.executable, MideaPy] + args, env=env,
                          capture_output=True, text=True, timeout=TIMEOUT)


def query_temp(target):
    """查当前室内温度，返回播报语句。"""
    r = run_midea(['status', target])
    if r.returncode != 0:
        sys.stderr.write('MIDEA_ERR [status]: %s\n' % (r.stderr or r.stdout).strip())
        sys.exit(1)
    indoor = re.search(r'indoor=([\d.]+)', r.stdout)
    sett = re.search(r'\btemp=([\d.]+)', r.stdout)
    if not indoor:
        sys.stderr.write('QUERY_TEMP_FAIL: %s\n' % r.stdout.strip())
        sys.exit(1)
    fmt = lambda v: '{:g}'.format(float(v))
    reply = '%s现在%s度' % (target, fmt(indoor.group(1)))
    if sett:
        reply += '，设定%s度' % fmt(sett.group(1))
    return reply + '。'


def query_humidity(target):
    """查当前室内湿度，返回播报语句。"""
    r = run_midea(['humidity', target])
    if r.returncode != 0:
        sys.stderr.write('MIDEA_ERR [humidity]: %s\n' % (r.stderr or r.stdout).strip())
        sys.exit(1)
    m = re.search(r'indoor_humidity=(\d+)', r.stdout)
    if not m:
        sys.stderr.write('QUERY_HUMIDITY_FAIL: %s\n' % r.stdout.strip())
        sys.exit(1)
    return '%s现在湿度%s%%。' % (target, m.group(1))


# ---- HA token (登录流程自刷新) ----

def _ha_post(path, data):
    body = json.dumps(data).encode('utf-8')
    req = urllib.request.Request(HABASE + path, data=body, method='POST',
                                 headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read().decode('utf-8'))


def ha_login():
    creds = json.load(open(CREEDS, encoding='utf-8'))
    client_id = 'http://localhost:8123/'
    d = _ha_post('/auth/login_flow', {'client_id': client_id,
                                      'handler': ['homeassistant', None],
                                      'redirect_uri': 'http://localhost:8123/'})
    fid = d['flow_id']
    d2 = _ha_post('/auth/login_flow/' + fid, {'username': creds['username'],
                                              'password': creds['password'],
                                              'client_id': client_id})
    code = d2['result']
    body = urllib.parse.urlencode({'grant_type': 'authorization_code',
                                   'client_id': client_id, 'code': code,
                                   'redirect_uri': 'http://localhost:8123/'}).encode()
    req = urllib.request.Request(HABASE + '/auth/token', data=body,
                                 headers={'Content-Type': 'application/x-www-form-urlencoded'})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read().decode('utf-8'))['access_token']


def ha_token():
    """取一个可用的 access token，失效则重新登录并缓存。"""
    try:
        tok = open(TOKENFILE, encoding='utf-8').read().strip()
        req = urllib.request.Request(HABASE + '/api/',
                                     headers={'Authorization': 'Bearer ' + tok})
        with urllib.request.urlopen(req, timeout=5):
            return tok
    except Exception:
        tok = ha_login()
        try:
            open(TOKENFILE, 'w', encoding='utf-8').write(tok)
        except Exception:
            pass
        return tok


def speak(text):
    token = ha_token()
    body = json.dumps({'entity_id': 'text.xiaomi_lx06_51a0_play_text', 'value': text}).encode('utf-8')
    req = urllib.request.Request(HABASE + '/api/services/text/set_value', data=body,
                                 headers={'Authorization': 'Bearer ' + token,
                                          'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=10):
        pass


def main():
    query = sys.argv[1] if len(sys.argv) > 1 else ''
    query = query.strip()
    if not query:
        print('NO_QUERY')
        sys.exit(1)

    try:
        intent = ask_llm(query)
    except Exception as e:
        sys.stderr.write('LLM_FAIL: %r\n' % (e,))
        sys.exit(1)

    target = intent.get('target') or '南卧'
    if target not in TARGETS:
        target = '南卧'
    power = intent.get('power')
    temp = intent.get('temp')
    mode = intent.get('mode')
    fan = intent.get('fan')
    q = intent.get('query')

    if q in ('temp', 'humidity'):
        if q == 'temp':
            reply = query_temp(target)
        else:
            reply = query_humidity(target)
        try:
            speak(reply)
        except Exception as e:
            sys.stderr.write('SPEAK_FAIL: %r\n' % (e,))
        print(reply)
        return

    has_action = power is not None or temp is not None or mode is not None or fan is not None
    if not has_action:
        print('')
        return

    results = []
    if power is False:
        results.append(('off', run_midea(['off', target])))
    else:
        results.append(('on', run_midea(['on', target])))
        if temp is not None:
            results.append(('temp %s' % temp, run_midea(['temp', str(int(temp)), target])))
        if mode:
            results.append(('mode %s' % mode, run_midea(['mode', mode, target])))
        if fan:
            results.append(('fan %s' % fan, run_midea(['fan', fan, target])))

    for label, r in results:
        if r.returncode != 0:
            sys.stderr.write('MIDEA_ERR [%s]: %s\n' % (label, (r.stderr or r.stdout).strip()))
            sys.exit(1)

    reply = compose_reply(intent, target)
    try:
        speak(reply)
    except Exception as e:
        sys.stderr.write('SPEAK_FAIL: %r\n' % (e,))
    print(reply)


if __name__ == '__main__':
    main()
