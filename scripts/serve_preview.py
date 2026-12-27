"""Dependency-free local preview server. The production UI lives in frontend/pages."""
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
from http.client import HTTPConnection
import os

ROOT=Path(__file__).resolve().parent.parent
class Handler(SimpleHTTPRequestHandler):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,directory=str(ROOT/"frontend/preview"),**kwargs)
    def do_GET(self):
        if self.path.startswith(("/api/","/health")): return self.proxy()
        if self.path=="/globals.css":
            data=(ROOT/"frontend/styles/globals.css").read_bytes()
            self.send_response(200); self.send_header("Content-Type","text/css"); self.end_headers()
            self.wfile.write(data); return
        super().do_GET()
    def do_POST(self): self.proxy()
    def do_PUT(self): self.proxy()
    def do_DELETE(self): self.proxy()
    def proxy(self):
        conn=HTTPConnection("127.0.0.1",int(os.getenv("BACKEND_PORT","8000")),timeout=120)
        try:
            body=self.rfile.read(int(self.headers.get("Content-Length","0")))
            headers={k:v for k,v in self.headers.items() if k.lower() in ("authorization","content-type","accept")}
            conn.request(self.command,self.path,body=body,headers=headers)
            response=conn.getresponse()
            self.send_response(response.status)
            self.send_header("Content-Type",response.getheader("Content-Type","application/json"))
            self.end_headers()
            while chunk:=response.read1(8192):
                self.wfile.write(chunk); self.wfile.flush()
        except (OSError,ConnectionError) as exc:
            self.log_error("Backend connection failed: %s",exc)
        finally: conn.close()
if __name__=="__main__":
    print("Twiggy local preview at http://localhost:3000",flush=True)
    ThreadingHTTPServer(("127.0.0.1",3000),Handler).serve_forever()
