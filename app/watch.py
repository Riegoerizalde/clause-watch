#!/usr/bin/env python3
"""ClauseWatch app: CLI + local web dashboard over the Studionet contract.

Reads need no key. Writes use a key file you point at with --key-file; the
key is read at call time and never printed or sent anywhere except as a
local signature.

  watch.py state                       every watch, as JSON
  watch.py alerts                      only the watches that need attention
  watch.py register --title T --url U --text-file terms.txt
  watch.py add-version 1 --text-file terms-new.txt
  watch.py acknowledge 1
  watch.py serve                       dashboard on http://127.0.0.1:8766
"""
import argparse, json
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from eth_account import Account
from genlayer_py import create_client, studionet

DEFAULT_CONTRACT = "0xaFAfDb4D5f94ab9BC87D5e0ee714C8Ad2364B930"
WRITES = {"register_document", "submit_version", "acknowledge"}
TOPICS = ["pricing", "refunds", "data", "termination", "disputes"]

def make_client(key_file=None):
    # the SDK wants an account even for reads; a throwaway one is enough
    account = Account.from_key(Path(key_file).expanduser().read_text().strip()) if key_file else Account.create()
    return create_client(chain=studionet, account=account), account

def hx(x):
    x = x.hex() if isinstance(x, (bytes, bytearray)) else str(x)
    return x if x.startswith("0x") else "0x" + x

def read_all(client, contract):
    return json.loads(client.read_contract(address=contract, function_name="get_all", args=[]))

def read_alerts(client, contract):
    return json.loads(client.read_contract(address=contract, function_name="get_alerts", args=[]))

def do_write(client, account, contract, fn, args):
    if fn not in WRITES:
        raise ValueError(f"write not allowed: {fn}")
    fees = client.estimate_transaction_fees_for_write(
        address=contract, function_name=fn, account=account, args=args)
    tx = hx(client.write_contract(address=contract, function_name=fn,
                                  account=account, args=args, fees=fees))
    receipt = client.wait_for_transaction_receipt(
        transaction_hash=tx, wait_until="decided", interval=3000, retries=60)
    return {"tx": tx, "lifecycle": receipt.get("lifecycle") if isinstance(receipt, dict) else None}

PAGE = """<!doctype html><meta charset=utf-8><title>ClauseWatch</title>
<style>body{font-family:system-ui;max-width:900px;margin:2rem auto;padding:0 1rem;line-height:1.5}
.card{border:1px solid #ccc;border-radius:12px;padding:1rem;margin:1rem 0}
.card.alert{border-color:#c62828;border-width:2px}.card.notice{border-color:#ef6c00}
.b{padding:.1rem .5rem;border-radius:99px;background:#eee;font-size:.85em;white-space:nowrap}
.MATERIAL{background:#ffcdd2}.MINOR{background:#ffe0b2}.NONE{background:#e8f5e9}
code{word-break:break-all}input,textarea,select{width:100%;margin:.2rem 0 .6rem;padding:.5rem}
button{padding:.5rem 1rem}details{margin:.4rem 0}pre{white-space:pre-wrap;background:#f6f6f6;padding:.6rem}</style>
<h1>ClauseWatch</h1>
<p>A text diff can't tell a rewrite from a rights change. GenLayer validators classify
each new version topic by topic; the contract keeps the frozen texts, their hashes, and
the alert status.</p>
<label>Show <select id=filter onchange=load()>
<option value=all>every watch</option><option value=alert>only pending alerts</option>
</select></label>
<div id=app>Loading the contract…</div>

<h2>Start watching a document</h2>
<label>Title<input id=title placeholder="Example Cloud - Terms of Service"></label>
<label>Source URL (recorded for provenance, never fetched at review time)
<input id=url placeholder="https://…"></label>
<label>Current text<textarea id=text rows=6></textarea></label>
<button onclick=register()>Register baseline</button>

<h2>Submit a new version</h2>
<label>Document id<input id=did type=number value=1></label>
<label>New text<textarea id=newtext rows=6></textarea></label>
<button onclick=addVersion()>Classify what changed</button>
<button onclick=ack()>Acknowledge alert for this id</button>
<pre id=out></pre>

<script>
const esc=s=>String(s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const TOPICS=["pricing","refunds","data","termination","disputes"];
async function load(){
 const d=await(await fetch('/api/state')).json();
 const only=document.getElementById('filter').value==='alert';
 const docs=d.documents.filter(x=>!only||x.alert!=='quiet');
 document.getElementById('app').innerHTML=docs.map(x=>`<div class="card ${x.alert}">
  <h3>#${x.id} ${esc(x.title)} <span class=b>${esc(x.alert)}</span></h3>
  <p>${x.source_url?`<a href="${esc(x.source_url)}">${esc(x.source_url)}</a> · `:''}
  registrant <code>${esc(x.registrant)}</code> · acknowledged up to v${x.acknowledged_version}</p>
  ${x.versions.map(v=>`<details ${v.version===x.versions.length?'open':''}>
    <summary><b>v${v.version}</b> ${esc(v.summary)} ·
    ${TOPICS.filter(t=>v.changes[t]).map(t=>`<span class="b ${v.changes[t]}">${t} ${v.changes[t]}</span>`).join(' ')
      ||'<span class=b>baseline</span>'}</summary>
    <p>sha256 <code>${esc(v.hash)}</code><br>submitted by <code>${esc(v.submitted_by)}</code></p>
    <pre>${esc(v.text)}</pre></details>`).join('')}
 </div>`).join('')||'<p>Nothing here yet.</p>';}
async function call(fn,args){
 const out=document.getElementById('out');out.textContent='Waiting for validator consensus…';
 const r=await fetch('/api/call',{method:'POST',headers:{'Content-Type':'application/json'},
  body:JSON.stringify({fn,args})});
 out.textContent=JSON.stringify(await r.json(),null,2);load();}
const val=id=>document.getElementById(id).value;
const register=()=>call('register_document',[val('title'),val('url'),val('text')]);
const addVersion=()=>call('submit_version',[Number(val('did')),val('newtext')]);
const ack=()=>call('acknowledge',[Number(val('did'))]);
load();
</script>"""

def serve(contract, key_file, port):
    client, account = make_client(key_file)
    class H(BaseHTTPRequestHandler):
        def _send(self, body, ctype="application/json"):
            b = body if isinstance(body, bytes) else body.encode()
            self.send_response(200); self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
        def do_GET(self):
            if self.path == "/api/state":
                self._send(json.dumps(read_all(client, contract)))
            elif self.path == "/api/alerts":
                self._send(json.dumps(read_alerts(client, contract)))
            else:
                self._send(PAGE, "text/html; charset=utf-8")
        def do_POST(self):
            d = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            try:
                self._send(json.dumps(do_write(client, account, contract, d["fn"], d["args"])))
            except Exception as e:
                self._send(json.dumps({"error": str(e)[:500]}))
        def log_message(self, *a): pass
    print(f"ClauseWatch on http://127.0.0.1:{port}  contract {contract}")
    HTTPServer(("127.0.0.1", port), H).serve_forever()

if __name__ == "__main__":
    p = argparse.ArgumentParser(); p.add_argument("--contract", default=DEFAULT_CONTRACT)
    p.add_argument("--key-file", default="~/.config/genlayer-portal/wallet.key")
    p.add_argument("--port", type=int, default=8766)
    p.add_argument("--title", default=""); p.add_argument("--url", default="")
    p.add_argument("--text-file", default="")
    p.add_argument("command", choices=["state", "alerts", "register", "add-version", "acknowledge", "serve"])
    p.add_argument("rest", nargs="*")
    a = p.parse_args()
    if a.command == "serve":
        serve(a.contract, a.key_file, a.port)
    elif a.command in ("state", "alerts"):
        c, _ = make_client()
        print(json.dumps(read_all(c, a.contract) if a.command == "state" else read_alerts(c, a.contract), indent=2))
    else:
        c, acct = make_client(a.key_file)
        if a.command == "register":
            text = Path(a.text_file).expanduser().read_text()
            print(json.dumps(do_write(c, acct, a.contract, "register_document", [a.title, a.url, text])))
        elif a.command == "add-version":
            text = Path(a.text_file).expanduser().read_text()
            print(json.dumps(do_write(c, acct, a.contract, "submit_version", [int(a.rest[0]), text])))
        else:
            print(json.dumps(do_write(c, acct, a.contract, "acknowledge", [int(a.rest[0])])))
