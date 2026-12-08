"""Schedule on HLAE's main-thread frame hook, including crossed demo ticks."""
from collections import defaultdict
from pathlib import Path
import xml.etree.ElementTree as ET


def write_schedule(client,actions,xml_path):
    by_tick=defaultdict(list)
    for action in actions:by_tick[action['tick']].append(action['cmd'])
    root=ET.Element('commandSystem');commands=ET.SubElement(root,'commands')
    for tick in sorted(by_tick):
        ET.SubElement(commands,'c',tick=str(tick)).text='; '.join(by_tick[tick])
    ET.ElementTree(root).write(xml_path,encoding='utf-8',xml_declaration=True)
    cfg=Path(client)/'game/csgo/cfg/pnw_hlae_batch.cfg'
    cfg.write_text('mirv_cvar_unhide_all\nsv_cheats 1\nengine_no_focus_sleep 0\nsnd_mute_losefocus 0\n'
                   'fps_max 0\nhost_framerate 64\nmirv_cmd enabled 1\nmirv_cmd load "'+Path(xml_path).as_posix()+'"\n',encoding='utf-8')
    return 'pnw_hlae_batch'
