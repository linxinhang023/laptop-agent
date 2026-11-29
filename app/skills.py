import json
from copy import deepcopy
from .config import ROOT
from .db import Session, SkillRelease

CATEGORIES = {
 'power': ('无法开机', ['无法开机','开不了机','不开机','power'], ['确认是否有进液、鼓包、焦味或异常发热；有则立即停止。','检查外部插座和原装适配器连接，记录充电指示灯。','拔除非必要外设，按该机型公开手册执行允许的电源复位；无说明则转人工。']),
 'display': ('黑屏无显示', ['黑屏','无显示','display'], ['记录电源灯、风扇和开机声音。','检查亮度和显示输出设置；条件允许时连接外接显示器。','记录外接屏结果，不拆机、不自行插拔内部排线。']),
 'crash': ('蓝屏重启卡死', ['蓝屏','重启','卡死','crash'], ['记录错误码和近期更新，不要求用户公开敏感日志。','如能进入系统，先备份重要文件，再使用厂商只读诊断。','对照最近软件或驱动变更；不自动重装系统或刷写固件。']),
 'battery': ('充电电池异常', ['充不进','充电','电池','battery'], ['检查是否鼓包、异味、异常发热；出现则停止使用并转人工。','确认适配器规格与连接；检查是否开启充电保护阈值。','读取系统电池健康信息，不拆卸内置电池。']),
 'thermal': ('过热风扇异常', ['过热','风扇','发热','关机','thermal'], ['确认无焦味、烟雾及严重异常发热。','确认通风口无遮挡，记录工作负载与系统温度。','使用厂商诊断读取风扇信息，不拆机清灰。']),
 'network': ('无线网络异常', ['wifi','wi-fi','蓝牙','无线','network'], ['比较其他设备和另一网络，区分环境与设备问题。','检查飞行模式、无线开关与设备管理器状态。','记录驱动版本和厂商诊断结果；不自动重置全部网络配置。']),
 'input': ('键盘触控板异常', ['键盘','触控板','input'], ['先确认是否进液或物理损坏。','检查触控板开关及辅助功能设置。','对比外接键鼠；运行厂商诊断，不拆键帽或机壳。']),
 'storage': ('硬盘启动异常', ['硬盘','磁盘','启动失败','无法进入系统','storage'], ['确认数据备份情况，禁止格式化、初始化或反复写盘。','记录启动报错和磁盘识别情况。','仅读取厂商健康诊断；出现故障告警或掉盘转人工。'])
}
RISK_WORDS = ['爆炸','起火','着火','鼓包','焦味','冒烟','烟雾','进液','烧焦','异常烫','异常发热','swollen','smoke']

def classify(symptom):
    value = symptom.lower()
    import re
    risk_text=value
    for word in RISK_WORDS:
        risk_text=re.sub(r'(没有|未发现|无|不存在|否认)\s*'+re.escape(word),'',risk_text)
    if any(word in risk_text for word in RISK_WORDS):
        return 'safety'
    for category, (_, words, _) in CATEGORIES.items():
        if any(word in value for word in words):
            return category
    return 'unknown'

def base_skill(category):
    name, _, steps = CATEGORIES[category]
    return {'category': category, 'name': name, 'version': '1.0',
            'steps': steps, 'stop': '安全异常立即停止；未知机型步骤不得猜测；不拆机、不擦除数据。'}

def load_skill(category):
    with Session() as s:
        release = s.query(SkillRelease).filter_by(category=category, status='active').first()
        if release:
            return {**deepcopy(release.document), 'release_id': release.id}
    path = ROOT / 'skills' / f'{category}.json'
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else base_skill(category)

def export_skills():
    for category in CATEGORIES:
        (ROOT / 'skills' / f'{category}.json').write_text(
            json.dumps(base_skill(category), ensure_ascii=False, indent=2), encoding='utf-8')
