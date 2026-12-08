"""One user-initiated primary-screen observation and one verified pointer action."""

import base64
import ctypes
import hashlib
import io
import os
import secrets
import threading
import time

_lock = threading.Lock()
_latest = {}


def screen():
    if os.name != "nt":
        raise ValueError("桌面定位目前支持 Windows 主屏幕")
    from PIL import ImageGrab

    api = ctypes.windll.user32
    api.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
    api.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
    previous = api.SetThreadDpiAwarenessContext(-4)
    try:
        return ImageGrab.grab().convert("RGB")
    finally:
        if previous:
            api.SetThreadDpiAwarenessContext(previous)


def fingerprint(image, x, y):
    return hashlib.sha256(
        image.crop((x - 48, y - 18, x + 48, y + 18)).tobytes()
    ).digest()


def observe():
    from local_ocr import recognize

    image = screen()
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    lines = recognize(buffer.getvalue())["lines"]
    targets = []
    for line in lines:
        x, y = (round(sum(p) / len(p)) for p in zip(*line["box"]))
        if 0 <= x < image.width and 0 <= y < image.height:
            targets.append(
                {"x": x, "y": y, "text": line["text"], "confidence": line["confidence"]}
            )
    nonce = secrets.token_hex(16)
    with _lock:
        _latest.clear()
        _latest.update(
            nonce=nonce,
            expires=time.monotonic() + 90,
            size=image.size,
            points=[
                (t["x"], t["y"], fingerprint(image, t["x"], t["y"])) for t in targets
            ],
        )
    image.thumbnail((1100, 700))
    thumb = io.BytesIO()
    image.save(thumb, "JPEG", quality=85)
    return {
        "nonce": nonce,
        "targets": targets,
        "preview": base64.b64encode(thumb.getvalue()).decode(),
        "click": os.environ.get("TOKENFLOW_PC_AGENT_EXECUTE") == "1",
    }


def act(data):
    kind = data.get("kind")
    if kind not in ("move", "click") or data.get("confirm") is not True:
        raise ValueError("请确认单次操作")
    if kind == "click" and os.environ.get("TOKENFLOW_PC_AGENT_EXECUTE") != "1":
        raise ValueError("点击未启用")
    with _lock:
        i = data.get("index")
        if (
            not _latest
            or data.get("nonce") != _latest["nonce"]
            or time.monotonic() > _latest["expires"]
            or type(i) != int
            or not 0 <= i < len(_latest["points"])
        ):
            raise ValueError("请重新识别屏幕")
        x, y, expected = _latest["points"][i]
        size = _latest["size"]
        _latest.clear()
    current = screen()
    if current.size != size or fingerprint(current, x, y) != expected:
        raise ValueError("目标区域已变化，已取消。请重新识别")
    api = ctypes.windll.user32
    if not api.SetPhysicalCursorPos(x, y):
        raise ValueError("无法移动指针")
    if kind == "click":
        api.mouse_event(2, 0, 0, 0, 0)
        api.mouse_event(4, 0, 0, 0, 0)
    return {"ok": True}


PAGE = r"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>桌面助手 · TokenFlow</title><style>
body{font:15px/1.65 system-ui;margin:5vh auto;padding:0 24px;max-width:920px;color:#252525}
a{color:inherit}button,input{padding:9px 14px;border-radius:12px;border:1px solid #ddd;background:white;font:inherit;margin:4px}
button:enabled{cursor:pointer}button:hover{background:#eee}#scan{background:#222;color:white}img{max-width:100%}
li{padding:7px;border-bottom:1px solid #eee;overflow-wrap:anywhere}small{color:#666}#status{font-weight:600}
</style><a href="/">← 返回对话</a><h1>桌面助手</h1>
<p>单次识别 Windows 主屏幕。按下按钮后有 4 秒切换到目标窗口。请先遮住私人信息。截图仅在本机处理，预览留在本页。</p>
<button id="scan">识别屏幕</button><input id="filter" placeholder="筛选屏幕文字"><p id="status" role="status"></p>
<img id="pic" alt=""><ol id="items"></ol>
<small>默认只移动指针。若要允许单次左键点击，可设置 TOKENFLOW_PC_AGENT_EXECUTE=1 后重启。请核对坐标和文字，避免对敏感操作使用。每次执行前会复查目标附近的像素，页面变化可能导致取消。</small>
<script>
const el=id=>document.getElementById(id),say=s=>el('status').textContent=s;
async function post(path,data){const r=await fetch('/api/studio/'+path,{method:'POST',headers:{'Content-Type':'application/json','X-TokenFlow-Token':'__TOKENFLOW_SESSION_TOKEN__'},body:JSON.stringify(data)});const v=await r.json();if(!r.ok)throw Error(v.error);return v}
async function delay(){for(let i=4;i;i--){say('请切换到目标窗口，'+i+' 秒后操作');await new Promise(r=>setTimeout(r,1000))}say('正在处理…')}
el('filter').oninput=()=>{for(const li of el('items').children)li.hidden=!li.textContent.toLowerCase().includes(el('filter').value.toLowerCase())};
el('scan').onclick=async()=>{el('scan').disabled=true;el('items').replaceChildren();el('pic').removeAttribute('src');
try{await delay();const v=await post('observe',{});el('pic').src='data:image/jpeg;base64,'+v.preview;
say('找到 '+v.targets.length+' 个文字区域。90 秒内可执行一次。');
v.targets.forEach((t,index)=>{const li=document.createElement('li');li.textContent=t.text+' · '+Math.round(t.confidence*100)+'% · ('+t.x+', '+t.y+') ';
for(const kind of v.click?['move','click']:['move']){const b=document.createElement('button');b.textContent=kind==='move'?'移到这里':'单击一次';
b.onclick=async()=>{if(!confirm(b.textContent+'「'+t.text+'」？确认后请在 4 秒内切回原窗口。'))return;
el('items').replaceChildren();el('scan').disabled=true;try{await delay();await post('act',{kind,index,nonce:v.nonce,confirm:true});say('已完成。继续操作请重新识别。')}catch(e){say(e.message)}finally{el('scan').disabled=false}};li.append(b)}
el('items').append(li)});el('filter').oninput()}catch(e){say(e.message)}finally{el('scan').disabled=false}};
</script></html>"""
