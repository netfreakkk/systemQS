"""Local LAN QR Code Phone Bridge: swap Shelf files, clipboard text, and use phone as a trackpad."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
import socket
import threading
import urllib.parse

import ctypes
from ctypes import wintypes

from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtGui import QPixmap

_user32 = ctypes.windll.user32
_user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
_user32.GetCursorPos.restype = wintypes.BOOL
_user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
_user32.SetCursorPos.restype = wintypes.BOOL
_user32.mouse_event.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, ctypes.c_size_t]
_user32.mouse_event.restype = None

MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010


def _local_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def _human_size(n: int) -> str:
    val = float(max(0, n))
    for unit in ("B", "KB", "MB", "GB"):
        if val < 1024.0 or unit == "GB":
            return f"{val:.0f} {unit}" if unit == "B" else f"{val:.1f} {unit}"
        val /= 1024.0
    return f"{n} B"


def _safe_unique_path(folder: str, raw_name: str) -> str:
    base = os.path.basename(urllib.parse.unquote(raw_name or "")).strip()
    for ch in '<>:"/\\|?*\x00':
        base = base.replace(ch, "_")
    base = base.strip(". ") or f"phone_upload_{int(threading.get_ident())}"
    stem, ext = os.path.splitext(base)
    cand = os.path.join(folder, base)
    n = 1
    while os.path.exists(cand):
        cand = os.path.join(folder, f"{stem} ({n}){ext}")
        n += 1
    return cand


_MOBILE_HTML = """<!doctype html>
<html>
<head>
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no">
<title>Origin Island — Phone Bridge</title>
<style>
  body { margin:0; background:#09090f; color:#f8fafc; font-family:system-ui,-apple-system,sans-serif; padding:16px; }
  h2 { font-size:16px; margin:0 0 12px; color:#a78bfa; letter-spacing:0.6px; }
  .card { background:#12131c; border:1px solid rgba(255,255,255,0.09); border-radius:14px; padding:12px; margin-bottom:14px; }
  .hdr { font-size:11px; color:#94a3b8; margin-bottom:8px; letter-spacing:0.5px; font-weight:700; }
  a.file { display:flex; justify-content:space-between; align-items:center; padding:10px 12px; background:rgba(255,255,255,0.05); border-radius:10px; color:#38bdf8; text-decoration:none; margin-bottom:6px; font-weight:600; font-size:14px; gap:8px; }
  a.file span.sz { color:#94a3b8; font-size:12px; font-weight:500; white-space:nowrap; }
  #pad { height:170px; background:radial-gradient(circle,#1e1b2e,#0f1018); border:1px solid rgba(167,139,250,0.35); border-radius:14px; touch-action:none; display:flex; align-items:center; justify-content:center; color:#64748b; font-size:13px; user-select:none; }
  .row { display:flex; gap:8px; margin-top:8px; }
  button { flex:1; padding:11px; border-radius:10px; border:1px solid rgba(255,255,255,0.12); background:rgba(255,255,255,0.07); color:#f8fafc; font-weight:600; font-size:14px; cursor:pointer; }
  button.primary { background:linear-gradient(135deg,#6366f1,#ec4899); border:none; }
  textarea { width:100%; box-sizing:border-box; background:#09090f; color:#f8fafc; border:1px solid rgba(255,255,255,0.12); border-radius:10px; padding:8px; margin-top:6px; }
  .prog { width:100%; height:7px; background:rgba(255,255,255,0.08); border-radius:99px; overflow:hidden; margin-top:8px; display:none; }
  .prog > div { height:100%; width:0%; background:linear-gradient(90deg,#38bdf8,#a78bfa); transition:width 0.1s; }
  .stat { font-size:12px; color:#94a3b8; margin-top:6px; min-height:16px; }
</style>
</head>
<body>
  <h2>ORIGIN ISLAND • PHONE BRIDGE</h2>
  <div class="card">
    <div class="hdr">SEND FILES TO PC (PHONE → PC)</div>
    <input id="upfile" type="file" multiple style="display:none" onchange="uploadSelected()">
    <div class="row" style="margin-top:0">
      <button class="primary" onclick="document.getElementById('upfile').click()">⬆ Select &amp; Send Files to PC</button>
    </div>
    <div class="prog" id="progWrap"><div id="progBar"></div></div>
    <div class="stat" id="upStat">Saves to PC Downloads\\OriginIsland &amp; stages on Drop Shelf</div>
  </div>
  <div class="card">
    <div class="hdr">DROP SHELF ON PC (PC → PHONE)</div>
    <div id="files">Loading...</div>
  </div>
  <div class="card">
    <div class="hdr">WIRELESS TRACKPAD &amp; MEDIA</div>
    <div id="pad">Drag to move mouse • Tap to click</div>
    <div class="row">
      <button onclick="btn('lclick')">Left Click</button>
      <button onclick="btn('rclick')">Right Click</button>
    </div>
    <div class="row">
      <button onclick="btn('prev')">⏮</button>
      <button onclick="btn('play_pause')">⏯ Play/Pause</button>
      <button onclick="btn('next')">⏭</button>
    </div>
  </div>
  <div class="card">
    <div class="hdr">SEND TEXT TO PC CLIPBOARD</div>
    <textarea id="clip" rows="2" placeholder="Paste link or note..."></textarea>
    <div class="row"><button onclick="sendClip()">Send to PC Clipboard</button></div>
    <div class="stat" id="clipStat"></div>
  </div>
<script>
function fmtSz(b){ if(b<1024)return b+' B'; if(b<1048576)return (b/1024).toFixed(1)+' KB'; if(b<1073741824)return (b/1048576).toFixed(1)+' MB'; return (b/1073741824).toFixed(2)+' GB'; }
async function loadFiles(){
  try {
    let r = await fetch('/api/files'); let d = await r.json();
    let box = document.getElementById('files');
    if(!d.files.length){ box.innerHTML='<span style="color:#64748b;font-size:13px;">No files on Drop Shelf yet.</span>'; return; }
    box.innerHTML = d.files.map((f,i)=>`<a class="file" href="/file/${i}"><span>⬇ ${f.name}</span><span class="sz">${f.size_str||''}</span></a>`).join('');
  } catch(e){}
}
function uploadOne(file, idx, total){
  return new Promise((resolve, reject)=>{
    const xhr = new XMLHttpRequest();
    xhr.open('POST', '/api/upload?name=' + encodeURIComponent(file.name));
    xhr.upload.onprogress = e=>{
      if(e.lengthComputable){
        let pct = Math.round((e.loaded/e.total)*100);
        document.getElementById('progBar').style.width = pct + '%';
        document.getElementById('upStat').textContent = `Sending (${idx}/${total}): ${file.name} (${pct}%)`;
      }
    };
    xhr.onload = ()=>{ if(xhr.status>=200 && xhr.status<300) resolve(); else reject(new Error('HTTP '+xhr.status)); };
    xhr.onerror = ()=>reject(new Error('Network error'));
    xhr.send(file);
  });
}
async function uploadSelected(){
  const inp = document.getElementById('upfile');
  const files = Array.from(inp.files || []);
  if(!files.length) return;
  const wrap = document.getElementById('progWrap');
  const bar = document.getElementById('progBar');
  const stat = document.getElementById('upStat');
  wrap.style.display = 'block'; bar.style.width = '0%';
  try {
    for(let i=0; i<files.length; i++){
      await uploadOne(files[i], i+1, files.length);
    }
    bar.style.width = '100%';
    stat.style.color = '#34d399';
    stat.textContent = `Sent ${files.length} file${files.length>1?'s':''} to PC!`;
    loadFiles();
  } catch(err){
    stat.style.color = '#f87171';
    stat.textContent = 'Upload failed: ' + err.message;
  } finally {
    inp.value = '';
  }
}
function btn(a){ fetch('/api/act',{method:'POST',body:JSON.stringify({action:a})}); }
function sendClip(){
  let el=document.getElementById('clip');
  let t=el.value;
  if(t){
    fetch('/api/clip',{method:'POST',body:JSON.stringify({text:t})}).then(()=>{
      document.getElementById('clipStat').textContent = 'Copied to PC clipboard!';
      el.value='';
    });
  }
}
let lx=null,ly=null,moved=false;
const pad=document.getElementById('pad');
pad.addEventListener('touchstart',e=>{ const t=e.touches[0]; lx=t.clientX; ly=t.clientY; moved=false; });
pad.addEventListener('touchmove',e=>{
  e.preventDefault(); const t=e.touches[0];
  let dx=Math.round((t.clientX-lx)*2.2), dy=Math.round((t.clientY-ly)*2.2);
  lx=t.clientX; ly=t.clientY;
  if(Math.abs(dx)+Math.abs(dy)>0){ moved=true; fetch('/api/move',{method:'POST',body:JSON.stringify({dx,dy})}); }
});
pad.addEventListener('touchend',()=>{ if(!moved) btn('lclick'); });
loadFiles(); setInterval(loadFiles, 4000);
</script>
</body>
</html>
"""


class PhoneBridgeServer(QObject):
    """On-demand LAN HTTP server + QR code generator for two-way Shelf transfers & Phone Trackpad."""

    clipboard_text_received = pyqtSignal(str)
    media_action_requested = pyqtSignal(str)
    file_received = pyqtSignal(str)

    def __init__(self, get_files_fn, save_dir: str | None = None, parent=None):
        super().__init__(parent)
        self._get_files = get_files_fn
        self._save_dir = save_dir or os.path.join(os.path.expanduser("~"), "Downloads", "OriginIsland")
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._url = ""

    def ensure_started(self) -> str:
        if self._httpd is not None:
            return self._url

        bridge = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                return

            def do_GET(self):
                if self.path == "/" or self.path.startswith("/?"):
                    body = _MOBILE_HTML.encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                elif self.path == "/api/files":
                    files = []
                    for p in bridge._get_files():
                        if os.path.exists(p):
                            try:
                                sz = os.path.getsize(p)
                            except OSError:
                                sz = 0
                            files.append({"name": os.path.basename(p), "size": sz, "size_str": _human_size(sz)})
                    body = json.dumps({"files": files}).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                elif self.path.startswith("/file/"):
                    try:
                        idx = int(self.path.split("/file/")[1].split("?")[0])
                        files = [p for p in bridge._get_files() if os.path.exists(p)]
                        fpath = files[idx]
                        fsize = os.path.getsize(fpath)
                        fname = urllib.parse.quote(os.path.basename(fpath))
                        self.send_response(200)
                        self.send_header("Content-Type", "application/octet-stream")
                        self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{fname}")
                        self.send_header("Content-Length", str(fsize))
                        self.end_headers()
                        with open(fpath, "rb") as f:
                            while True:
                                chunk = f.read(262144)
                                if not chunk:
                                    break
                                self.wfile.write(chunk)
                    except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                        pass
                    except Exception:
                        try:
                            self.send_error(404)
                        except Exception:
                            pass
                else:
                    self.send_error(404)

            def do_POST(self):
                parsed = urllib.parse.urlparse(self.path)
                if parsed.path == "/api/upload":
                    try:
                        length = int(self.headers.get("Content-Length", "0") or "0")
                    except ValueError:
                        length = 0
                    if length <= 0:
                        self.send_error(400, "Missing Content-Length")
                        return

                    qs = urllib.parse.parse_qs(parsed.query)
                    raw_name = (qs.get("name") or [self.headers.get("X-Filename", "")] )[0]
                    os.makedirs(bridge._save_dir, exist_ok=True)
                    dst = _safe_unique_path(bridge._save_dir, raw_name)
                    tmp = dst + ".part"
                    remaining = length
                    try:
                        with open(tmp, "wb") as f:
                            while remaining > 0:
                                chunk = self.rfile.read(min(262144, remaining))
                                if not chunk:
                                    raise IOError("Unexpected EOF during upload")
                                f.write(chunk)
                                remaining -= len(chunk)
                        os.replace(tmp, dst)
                        bridge.file_received.emit(dst)
                        resp = json.dumps({"ok": True, "name": os.path.basename(dst)}).encode("utf-8")
                        self.send_response(200)
                        self.send_header("Content-Type", "application/json")
                        self.send_header("Content-Length", str(len(resp)))
                        self.end_headers()
                        self.wfile.write(resp)
                    except Exception:
                        try:
                            if os.path.exists(tmp):
                                os.remove(tmp)
                        except OSError:
                            pass
                        try:
                            self.send_error(500, "Upload failed")
                        except Exception:
                            pass
                    return

                length = int(self.headers.get("Content-Length", "0") or "0")
                raw = self.rfile.read(min(65536, length)).decode("utf-8", errors="ignore")
                try:
                    data = json.loads(raw) if raw else {}
                except Exception:
                    data = {}

                if parsed.path == "/api/move":
                    pt = wintypes.POINT()
                    _user32.GetCursorPos(ctypes.byref(pt))
                    _user32.SetCursorPos(pt.x + int(data.get("dx", 0)), pt.y + int(data.get("dy", 0)))
                elif parsed.path == "/api/act":
                    act = data.get("action", "")
                    if act == "lclick":
                        _user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
                        _user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
                    elif act == "rclick":
                        _user32.mouse_event(MOUSEEVENTF_RIGHTDOWN, 0, 0, 0, 0)
                        _user32.mouse_event(MOUSEEVENTF_RIGHTUP, 0, 0, 0, 0)
                    elif act in ("prev", "play_pause", "next"):
                        bridge.media_action_requested.emit(act)
                elif parsed.path == "/api/clip":
                    txt = str(data.get("text", "")).strip()
                    if txt:
                        bridge.clipboard_text_received.emit(txt)

                self.send_response(200)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"ok")

        self._httpd = ThreadingHTTPServer(("0.0.0.0", 0), Handler)
        port = self._httpd.server_port
        self._url = f"http://{_local_ip()}:{port}"
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()
        return self._url

    def qr_pixmap(self, size: int = 128) -> QPixmap:
        url = self.ensure_started()
        try:
            import qrcode
        except ImportError:
            return QPixmap()
        qr = qrcode.QRCode(border=1, box_size=4)
        qr.add_data(url)
        qr.make(fit=True)
        img = qr.make_image(fill_color="#050507", back_color="#F8FAFC")
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        pix = QPixmap()
        pix.loadFromData(buf.getvalue())
        return pix.scaled(size, size)

    def stop(self):
        if self._httpd is not None:
            try:
                self._httpd.shutdown()
                self._httpd.server_close()
            except Exception:
                pass
            self._httpd = None
