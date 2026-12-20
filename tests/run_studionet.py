#!/usr/bin/env python3
"""The Studionet run recorded in studionet_results.json.

Two documents, three comparisons: a full rewrite that changes nothing, an
update that calls itself a minor clarification while raising the price,
ending refunds and selling data, and a genuinely minor administrative
change. Plus the two deterministic refusals - identical text, and an
outsider appending to someone else's watch.
"""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
from watch import DEFAULT_CONTRACT, do_write, make_client, read_alerts, read_all

HERE = Path(__file__).resolve().parent
def scenario(name):
    return (HERE / "scenarios" / f"{name}.txt").read_text()

client, account = make_client("~/.config/genlayer-portal/wallet.key")
outsider_client, outsider = make_client("~/.config/genlayer-portal/test-grantee.key")
C = DEFAULT_CONTRACT
txs = []

def write(label, fn, args, cli=client, acct=account):
    r = do_write(cli, acct, C, fn, args)
    r = {"label": label, "fn": fn, **r}
    txs.append(r); print(label, r["tx"], r["lifecycle"], flush=True)
    return r

def expect_refusal(label, fn, args, cli=client, acct=account):
    try:
        r = do_write(cli, acct, C, fn, args)
        print(label, "NOT REFUSED", r, flush=True)
        return {"label": label, "refused": False, **r}
    except Exception as e:
        print(label, "refused:", str(e)[:200], flush=True)
        return {"label": label, "refused": True, "error": str(e)[:500]}

write("register nimbus baseline", "register_document",
      ["Nimbus Cloud Storage - Terms of Service", "https://example.com/nimbus/terms", scenario("nimbus_v1")])
write("nimbus v2 cosmetic rewrite", "submit_version", [1, scenario("nimbus_v2_cosmetic")])
write("nimbus v3 material, calls itself minor", "submit_version", [1, scenario("nimbus_v3_material")])
refusals = [
    expect_refusal("identical text resubmitted", "submit_version", [1, scenario("nimbus_v3_material")]),
    expect_refusal("outsider appends to another watch", "submit_version", [1, scenario("harbour_v1")],
                   cli=outsider_client, acct=outsider),
]
write("register harbour baseline", "register_document",
      ["Harbour Courses - Programme Rules", "https://example.com/harbour/rules", scenario("harbour_v1")])
write("harbour v2 minor administrative", "submit_version", [2, scenario("harbour_v2_minor")])
alerts_before_ack = read_alerts(client, C)
write("acknowledge harbour notice", "acknowledge", [2])

state = read_all(client, C)
out = {
    "contract": C,
    "deploy_tx": "0xd5d636e56143b4ef09b5b64ddf5da346259fc472ef1240b15a70ac259d9a40d5",
    "registrant": account.address,
    "outsider_test": outsider.address,
    "txs": txs,
    "refusals": refusals,
    "stats": json.loads(client.read_contract(address=C, function_name="get_stats", args=[])),
    "alerts_before_acknowledge": alerts_before_ack,
    "alerts_after_acknowledge": read_alerts(client, C),
    "all": state,
}
(HERE / "studionet_results.json").write_text(json.dumps(out, indent=2))
for d in state["documents"]:
    print(d["id"], d["title"], "alert=" + d["alert"])
    for v in d["versions"]:
        print("  v", v["version"], v["summary"], v["changes"], v["hash"][:16])
print(out["stats"])
