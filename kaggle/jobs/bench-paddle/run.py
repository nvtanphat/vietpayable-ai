"""Parallel T4 kernel: benchmark PP-OCRv5 (vi) and inspect/load PaddleOCR-VL-1.8 on Kaggle."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path
from typing import Any

os.environ.setdefault("HF_HOME", "/tmp/hf_home")
Path(os.environ["HF_HOME"]).mkdir(parents=True, exist_ok=True)
OUT_DIR = Path("/kaggle/working") if Path("/kaggle/working").is_dir() else Path.cwd()
WORK_DATA = Path("/tmp/vp_pad_data")


def _run(cmd: list[str], timeout: int = 360) -> dict[str, Any]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return {"ok": p.returncode == 0, "rc": p.returncode, "stdout": p.stdout[-1500:], "stderr": p.stderr[-1500:]}
    except Exception as exc:
        return {"ok": False, "rc": -1, "stdout": "", "stderr": f"{type(exc).__name__}: {exc}"}


def _load_dev_samples(limit: int = 10) -> list[dict[str, Any]]:
    zips = sorted(Path("/kaggle/input").rglob("synthetic_vat_dataset.zip"))
    if WORK_DATA.exists():
        shutil.rmtree(WORK_DATA)
    WORK_DATA.mkdir(parents=True, exist_ok=True)
    if zips:
        with zipfile.ZipFile(zips[0], "r") as zf:
            names = set(zf.namelist())
            zf.extract("manifest.jsonl", WORK_DATA)
            rows = [json.loads(ln) for ln in (WORK_DATA / "manifest.jsonl").read_text(encoding="utf-8").splitlines()]
            picked = [r for r in rows if r.get("split") == "dev" and r.get("dev_subset") == "selection"][:limit]
            out = []
            for r in picked:
                img_rel = f"dev/{r['document_id']}/{r['pages'][0]}"
                canon_rel = f"dev/{r['document_id']}/canonical.json"
                if img_rel in names and canon_rel in names:
                    zf.extract(img_rel, WORK_DATA)
                    zf.extract(canon_rel, WORK_DATA)
                    out.append({"id": r["document_id"], "channel": r["channel"], "img": str(WORK_DATA / img_rel), "canon": json.loads((WORK_DATA / canon_rel).read_text(encoding="utf-8"))})
            return out
    manifests = sorted(Path("/kaggle/input").rglob("manifest.jsonl"))
    if not manifests:
        return []
    root = manifests[0].parent
    rows = [json.loads(ln) for ln in manifests[0].read_text(encoding="utf-8").splitlines()]
    picked = [r for r in rows if r.get("split") == "dev" and r.get("dev_subset") == "selection"][:limit]
    out = []
    for r in picked:
        dd = root / "dev" / r["document_id"]
        if (dd / r["pages"][0]).is_file() and (dd / "canonical.json").is_file():
            out.append({"id": r["document_id"], "channel": r["channel"], "img": str(dd / r["pages"][0]), "canon": json.loads((dd / "canonical.json").read_text(encoding="utf-8"))})
    return out


def _eval_paddleocr_vi(samples: list[dict[str, Any]]) -> dict[str, Any]:
    if not samples:
        return {"status": "BLOCKED", "reason": "No dev sample images located"}
    payload = [{"id": s["id"], "channel": s["channel"], "img": s["img"], "inv_num": s["canon"]["invoice_number"], "mst": s["canon"]["seller"]["tax_id"], "total": s["canon"]["total_amount"]} for s in samples]
    p_file = WORK_DATA / "samples.json"
    p_file.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    code = (
        "import json, os, time\n"
        "os.environ['FLAGS_use_mkldnn']='0'\n"
        "os.environ['FLAGS_enable_pir_api']='0'\n"
        "from paddleocr import PaddleOCR\n"
        f"items=json.load(open(r'{p_file}', encoding='utf-8'))\n"
        "ocr=PaddleOCR(lang='vi', use_textline_orientation=True, enable_mkldnn=False)\n"
        "hits={'invoice_number':0,'seller_tax_id':0,'total_amount':0}\n"
        "lats=[]\n"
        "for it in items:\n"
        "  t0=time.perf_counter()\n"
        "  res=ocr.predict(it['img'])\n"
        "  lats.append((time.perf_counter()-t0)*1000)\n"
        "  txt=' '.join(str(x) for r in res for x in (r.get('rec_texts',[]) if isinstance(r,dict) else []))\n"
        "  compact=txt.replace(' ','').replace('.','').replace(',','')\n"
        "  hits['invoice_number'] += int(it['inv_num'] in compact)\n"
        "  hits['seller_tax_id'] += int(it['mst'] in compact)\n"
        "  hits['total_amount'] += int(it['total'] in compact)\n"
        "lats.sort(); n=len(items)\n"
        "print('METRICS=' + json.dumps({'docs':n,'recall':{k:round(v/n,4) for k,v in hits.items()},'p50_ms':round(lats[n//2],1),'p95_ms':round(lats[min(n-1,int(n*0.95))],1)}))\n"
    )
    res = _run([sys.executable, "-c", code], timeout=600)
    parsed = None
    for line in res["stdout"].splitlines():
        if line.startswith("METRICS="):
            parsed = json.loads(line[len("METRICS="):])
    return {"status": "PASS" if res["ok"] and parsed else "FAIL", "metrics": parsed, "detail": res}


def main() -> None:
    t0 = time.perf_counter()
    report: dict[str, Any] = {"gate": "G2-PADDLE-BENCH-T4", "python": sys.version}
    from huggingface_hub import HfApi

    api = HfApi()
    try:
        info = api.model_info("PaddlePaddle/PaddleOCR-VL-1.8")
        tags = list(getattr(info, "tags", []) or [])
        lic = next((t.split(":", 1)[1] for t in tags if t.startswith("license:")), "unknown")
        report["paddleocr_vl_18_hf"] = {"exists": True, "sha": getattr(info, "sha", "unknown"), "license": lic, "gated": bool(getattr(info, "gated", False)), "pipeline_tag": getattr(info, "pipeline_tag", None)}
    except Exception as exc:
        report["paddleocr_vl_18_hf"] = {"exists": False, "error": f"{type(exc).__name__}: {exc}"}

    p_ocr = _run([sys.executable, "-m", "pip", "install", "-q", "paddleocr"], timeout=300)
    p_pad = _run([sys.executable, "-m", "pip", "install", "-q", "paddlepaddle"], timeout=300)
    report["install_ok"] = p_ocr["ok"] and p_pad["ok"]
    samples = _load_dev_samples(limit=10)
    report["samples_loaded"] = len(samples)
    if report["install_ok"] and samples:
        report["pp_ocr_vi_dev"] = _eval_paddleocr_vi(samples)
        # Test whether PaddleOCR-VL-1.8 (pinned revision) loads & runs 1 forward pass on T4 FP16.
        vl_sample = samples[0]["img"]
        vl_check = _run([
            sys.executable, "-c",
            "import os, time, torch\n"
            "from PIL import Image\n"
            "from transformers import AutoModelForCausalLM, AutoProcessor\n"
            "rev='7ce6ff8e4aac449e61f6086641912161b09216ae'\n"
            "proc=AutoProcessor.from_pretrained('PaddlePaddle/PaddleOCR-VL-1.8', revision=rev, trust_remote_code=True)\n"
            "m=AutoModelForCausalLM.from_pretrained('PaddlePaddle/PaddleOCR-VL-1.8', revision=rev, trust_remote_code=True, dtype=torch.float16, device_map={'':0})\n"
            "m.eval()\n"
            f"im=Image.open(r'{vl_sample}').convert('RGB')\n"
            "msgs=[{'role':'user','content':[{'type':'image','image':im},{'type':'text','text':'OCR:'}]}]\n"
            "inp=proc.apply_chat_template(msgs, tokenize=True, add_generation_prompt=True, return_dict=True, return_tensors='pt').to('cuda:0')\n"
            "t0=time.perf_counter()\n"
            "with torch.inference_mode(): out=m.generate(**inp, max_new_tokens=256)\n"
            "txt=proc.batch_decode(out[:, inp['input_ids'].shape[-1]:], skip_special_tokens=True)[0]\n"
            "print('VL_OK lat_ms=', round((time.perf_counter()-t0)*1000,1), 'vram_gb=', round(torch.cuda.max_memory_allocated(0)/1024**3,2), 'len=', len(txt), 'head=', repr(txt[:200]))\n",
        ], timeout=420)
        report["paddleocr_vl_18_t4_smoke"] = vl_check
    else:
        report["pp_ocr_vi_dev"] = {"status": "BLOCKED", "reason": "install failed or samples missing"}

    report["status"] = "PASS" if report["pp_ocr_vi_dev"].get("status") == "PASS" else "BLOCKED"
    report["elapsed_seconds"] = round(time.perf_counter() - t0, 2)
    report["elapsed_gpu_hours"] = round((time.perf_counter() - t0) / 3600.0, 4)
    out = OUT_DIR / "paddle_eligibility_report.json"
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    (OUT_DIR / "manifest.sha256").write_text(f"{hashlib.sha256(out.read_bytes()).hexdigest()}  {out.name}\n", encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    if WORK_DATA.exists():
        shutil.rmtree(WORK_DATA, ignore_errors=True)


if __name__ == "__main__":
    main()
