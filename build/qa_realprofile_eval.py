# -*- coding: utf-8 -*-
"""用【真实数据 profile 克隆】跑页面，无头浏览器直接读用户全套真实数据。
   - 本地 HTTPS 443 提供 HTML（自签证书 mztool.local）
   - Edge --host-resolver-rules 把 mztool.local 指到 127.0.0.1
   - --user-data-dir 指向 shots/realclone/EBWebView（真实 profile 克隆）
   - 页面 origin = https://mztool.local，localStorage/IndexedDB 读到全部真实数据
   绝不修改真实目录（只用克隆）。

用法: python build\\qa_realprofile_eval.py <探针js> [输出json]
"""
import base64, functools, http.server, json, os, socket, ssl, struct
import subprocess, sys, threading, time, urllib.request

WS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
HTML = os.path.join(WS, "shots", "dist", "梦幻西游实用工具箱-复刻版.html")
CLONE = os.path.join(WS, "shots", "realclone", "EBWebView")
CRT = os.path.join(WS, "shots", "mztool.crt")
KEY = os.path.join(WS, "shots", "mztool.key")
PAGE = open(HTML, "rb").read()
PORT_WEB = 443
PORT_CDP = 9459

class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(PAGE)))
        self.end_headers()
        self.wfile.write(PAGE)
    def handle(self):
        try: super().handle()
        except (ConnectionResetError, BrokenPipeError, ConnectionAbortedError): pass

srv = http.server.ThreadingHTTPServer(("127.0.0.1", PORT_WEB), H)
ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
ctx.load_cert_chain(CRT, KEY)
srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
threading.Thread(target=srv.serve_forever, daemon=True).start()

resolver = "MAP mztool.local 127.0.0.1"
p = subprocess.Popen([EDGE, "--headless=new", "--disable-gpu", "--hide-scrollbars",
                      "--noerrdialogs", "--disable-crash-reporter", "--disable-breakpad",
                      "--ignore-certificate-errors", "--remote-allow-origins=*",
                      "--host-resolver-rules=" + resolver,
                      "--remote-debugging-port=%d" % PORT_CDP,
                      "--user-data-dir=%s" % CLONE, "https://mztool.local/"],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
sock = None
try:
    tg = None
    for _ in range(30):
        try:
            tg = json.load(urllib.request.urlopen("http://127.0.0.1:%d/json/list" % PORT_CDP, timeout=2))
            break
        except Exception: time.sleep(1)
    if not tg: raise RuntimeError("CDP 未就绪")
    ws = [t for t in tg if t.get("type") == "page"][0]["webSocketDebuggerUrl"]
    host, port = ws.split("//")[1].split("/")[0].split(":")
    path = "/" + ws.split("//")[1].split("/", 1)[1]
    sock = socket.create_connection((host, int(port)), timeout=180)
    key = base64.b64encode(os.urandom(16)).decode()
    sock.sendall((f"GET {path} HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\n"
                  f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
                  "Sec-WebSocket-Version: 13\r\n\r\n").encode())
    buf = b""
    while b"\r\n\r\n" not in buf: buf += sock.recv(4096)
    mid = [0]

    def send(m, pr=None):
        mid[0] += 1
        pay = json.dumps({"id": mid[0], "method": m, "params": pr or {}}).encode()
        mask = os.urandom(4); h = bytes([0x81]); ln = len(pay)
        if ln < 126: h += bytes([0x80 | ln])
        elif ln < 65536: h += bytes([0x80 | 126]) + struct.pack(">H", ln)
        else: h += bytes([0x80 | 127]) + struct.pack(">Q", ln)
        sock.sendall(h + mask + bytes(x ^ mask[i % 4] for i, x in enumerate(pay)))
        return mid[0]

    def rd(n):
        d = b""
        while len(d) < n:
            c = sock.recv(n - len(d))
            if not c: raise EOFError
            d += c
        return d

    def recv():
        pay = b""
        while True:
            h = rd(2); fin = h[0] & 0x80; op = h[0] & 0x0f; ln = h[1] & 0x7f
            if ln == 126: ln = struct.unpack(">H", rd(2))[0]
            elif ln == 127: ln = struct.unpack(">Q", rd(8))[0]
            pay += rd(ln)
            if op == 9: continue
            if fin: break
        return json.loads(pay.decode())

    def wait_id(rid, timeout=120):
        end = time.time() + timeout
        while time.time() < end:
            msg = recv()
            if msg.get("id") == rid: return msg.get("result", {})
        return {}

    send("Page.enable"); send("Runtime.enable")
    time.sleep(6)  # 等页面从 HTTPS 加载 + 首帧渲染

    js_file = sys.argv[1]
    js = open(os.path.join(WS, "build", js_file), encoding="utf-8").read()
    ev_rid = send("Runtime.evaluate", {"expression": js, "returnByValue": True, "awaitPromise": True})
    r = wait_id(ev_rid, 90)
    if r.get("exceptionDetails"):
        result = {"__exception": r["exceptionDetails"].get("text"),
                  "detail": str(r["exceptionDetails"])[:600]}
    else:
        result = r.get("result", {}).get("value")

    text = json.dumps(result, ensure_ascii=False, indent=2) if not isinstance(result, str) else result
    out_path = sys.argv[2] if len(sys.argv) > 2 else None
    if out_path:
        with open(out_path, "w", encoding="utf-8") as f: f.write(text)
        print("written:", out_path)
    else:
        print(text)
finally:
    try:
        if sock: sock.close()
        subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       creationflags=0x08000000)
    except Exception: pass
    srv.shutdown()
