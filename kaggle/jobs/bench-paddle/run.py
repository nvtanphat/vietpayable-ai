"""Parallel T4 kernel: fair G2 screening of PP-OCRv5 (pinned) + PaddleOCR-VL-1.8 on dev cohort."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

os.environ.setdefault("HF_HOME", "/tmp/hf_home")
Path(os.environ["HF_HOME"]).mkdir(parents=True, exist_ok=True)
OUT_DIR = Path("/kaggle/working") if Path("/kaggle/working").is_dir() else Path.cwd()
WORK_SRC = Path("/tmp/vp_pad_src")
WORK_DATA = Path("/tmp/vp_pad_data")


def _run(cmd: list[str], timeout: int = 600) -> dict[str, Any]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return {"ok": p.returncode == 0, "rc": p.returncode, "stdout": p.stdout[-3000:], "stderr": p.stderr[-1500:]}
    except Exception as exc:
        return {"ok": False, "rc": -1, "stdout": "", "stderr": f"{type(exc).__name__}: {exc}"}


def _eval_pp_ocr_v5(cohort_file: Path) -> dict[str, Any]:
    """Run PP-OCRv5 explicitly pinned (no silent PP-OCRv6 auto-swap) & log resolved weights."""
    code = (
        "import json, os, sys, time\n"
        f"sys.path.insert(0, r'{WORK_SRC / 'src'}')\n"
        "os.environ['FLAGS_use_mkldnn']='0'; os.environ['FLAGS_enable_pir_api']='0'\n"
        f"os.environ['VIETPAYABLE_ROOT']=r'{WORK_SRC}'\n"
        "from pathlib import Path\n"
        "from paddleocr import PaddleOCR\n"
        "from document_ai.eval.error_analysis import evidence_support_from_text, parse_kv_from_ocr_text, summarize_with_taxonomy\n"
        f"items=json.load(open(r'{cohort_file}', encoding='utf-8'))\n"
        "ocr_kwargs={'lang':'vi','use_textline_orientation':True,'enable_mkldnn':False}\n"
        "try:\n"
        "  ocr=PaddleOCR(ocr_version='PP-OCRv5', **ocr_kwargs)\n"
        "  pin_mode='explicit_PP-OCRv5'\n"
        "except Exception as e:\n"
        "  ocr=PaddleOCR(**ocr_kwargs)\n"
        "  pin_mode='fallback_default:' + type(e).__name__\n"
        "resolved=sorted(str(p.name) for p in (Path.home()/'.paddlex').rglob('*') if p.is_dir() and ('OCR' in p.name or 'PP-' in p.name))\n"
        "recs=[]; lats=[]\n"
        "for it in items:\n"
        "  t0=time.perf_counter()\n"
        "  txts=[]\n"
        "  for img_path in it['imgs'][:2]:\n"
        "    res=ocr.predict(img_path)\n"
        "    txts.extend(str(x) for r in res for x in (r.get('rec_texts',[]) if isinstance(r,dict) else []))\n"
        "  lats.append((time.perf_counter()-t0)*1000)\n"
        "  raw=' '.join(txts)\n"
        "  pred=parse_kv_from_ocr_text(raw)\n"
        "  recs.append({'document_id':it['id'],'channel':it['channel'],'stratum':it['stratum'],'gold':it['gold'],'pred':pred,'evidence_supported':evidence_support_from_text(pred, raw)})\n"
        "lats.sort(); n=len(lats)\n"
        "try:\n"
        "  from paddleocr import PPStructureV3\n"
        "  st_v3='available'\n"
        "except Exception as e:\n"
        "  st_v3='unavailable:' + type(e).__name__\n"
        "out={'pin_mode':pin_mode,'pp_structure_v3':st_v3,'resolved_models':resolved[:20],'taxonomy':summarize_with_taxonomy(recs),'p50_latency_ms':round(lats[n//2],1),'p95_latency_ms':round(lats[min(n-1,int(n*0.95))],1),'evaluated_doc_ids':[it['id'] for it in items]}\n"
        "print('PP_RESULT=' + json.dumps(out, ensure_ascii=False))\n"
    )
    res = _run([sys.executable, "-c", code], timeout=2400)
    parsed = next((json.loads(ln[10:]) for ln in res["stdout"].splitlines() if ln.startswith("PP_RESULT=")), None)
    return {"status": "PASS" if res["ok"] and parsed else "FAIL", "result": parsed, "detail": None if parsed else res}


def _eval_paddleocr_vl(cohort_file: Path) -> dict[str, Any]:
    """Run pinned PaddleOCR-VL-1.8 FP16 on T4 over first 10 cohort docs to measure quality & latency."""
    code = (
        "import json, os, sys, time, torch\n"
        f"sys.path.insert(0, r'{WORK_SRC / 'src'}')\n"
        f"os.environ['VIETPAYABLE_ROOT']=r'{WORK_SRC}'\n"
        "from PIL import Image\n"
        "from transformers import AutoModelForCausalLM, AutoProcessor\n"
        "from document_ai.eval.error_analysis import evidence_support_from_text, parse_kv_from_ocr_text, summarize_with_taxonomy\n"
        "rev='7ce6ff8e4aac449e61f6086641912161b09216ae'\n"
        "proc=AutoProcessor.from_pretrained('PaddlePaddle/PaddleOCR-VL-1.8', revision=rev, trust_remote_code=True)\n"
        "m=AutoModelForCausalLM.from_pretrained('PaddlePaddle/PaddleOCR-VL-1.8', revision=rev, trust_remote_code=True, dtype=torch.float16, device_map={'':0})\n"
        "m.eval()\n"
        f"items=json.load(open(r'{cohort_file}', encoding='utf-8'))[:10]\n"
        "recs=[]; lats=[]\n"
        "for it in items:\n"
        "  im=Image.open(it['imgs'][0]).convert('RGB')\n"
        "  msgs=[{'role':'user','content':[{'type':'image','image':im},{'type':'text','text':'OCR:'}]}]\n"
        "  inp=proc.apply_chat_template(msgs, tokenize=True, add_generation_prompt=True, return_dict=True, return_tensors='pt').to('cuda:0')\n"
        "  t0=time.perf_counter()\n"
        "  with torch.inference_mode(): out=m.generate(**inp, max_new_tokens=512)\n"
        "  lats.append((time.perf_counter()-t0)*1000)\n"
        "  txt=proc.batch_decode(out[:, inp['input_ids'].shape[-1]:], skip_special_tokens=True)[0]\n"
        "  pred=parse_kv_from_ocr_text(txt)\n"
        "  recs.append({'document_id':it['id'],'channel':it['channel'],'stratum':it['stratum'],'gold':it['gold'],'pred':pred,'evidence_supported':evidence_support_from_text(pred, txt)})\n"
        "lats.sort(); n=len(lats)\n"
        "res={'revision':rev,'docs':n,'taxonomy':summarize_with_taxonomy(recs),'p50_latency_ms':round(lats[n//2],1),'p95_latency_ms':round(lats[min(n-1,int(n*0.95))],1),'peak_vram_gb':round(torch.cuda.max_memory_allocated(0)/1024**3,2)}\n"
        "print('VL_RESULT=' + json.dumps(res, ensure_ascii=False))\n"
    )
    res = _run([sys.executable, "-c", code], timeout=1800)
    parsed = next((json.loads(ln[10:]) for ln in res["stdout"].splitlines() if ln.startswith("VL_RESULT=")), None)
    return {"status": "PASS" if res["ok"] and parsed else "FAIL", "result": parsed, "detail": None if parsed else res}


def main() -> None:
    t0 = time.perf_counter()
    _run([sys.executable, "-m", "pip", "install", "-q", "PyYAML", "pydantic", "pydantic-settings", "defusedxml", "paddleocr", "paddlepaddle"], timeout=360)
    manifests = sorted(Path("/kaggle/input").rglob("source_manifest.json"))
    if WORK_SRC.exists():
        shutil.rmtree(WORK_SRC)
    shutil.copytree(manifests[0].parent / "vietpayable_src", WORK_SRC)
    sys.path.insert(0, str(WORK_SRC / "src"))
    os.environ["VIETPAYABLE_ROOT"] = str(WORK_SRC)
    from document_ai.eval.benchmark_helpers import gold_view_from_canonical, locate_source_and_dataset, select_stratified_dev_cohort

    _, data_root = locate_source_and_dataset(WORK_SRC, WORK_DATA)
    cohort_limit = int(os.environ.get("SCREEN_DEV_DOCS", "30"))
    cohort = select_stratified_dev_cohort(data_root, limit=cohort_limit)
    payload = [
        {
            "id": r["document_id"], "channel": r["channel"], "stratum": r["stratum"],
            "imgs": [str(data_root / "dev" / r["document_id"] / pg) for pg in r["pages"][:2]],
            "gold": gold_view_from_canonical(json.loads((data_root / "dev" / r["document_id"] / "canonical.json").read_text(encoding="utf-8"))),
        }
        for r in cohort
    ]
    cohort_file = WORK_DATA / "paddle_cohort.json"
    cohort_file.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    from huggingface_hub import HfApi

    info = HfApi().model_info("PaddlePaddle/PaddleOCR-VL-1.8")
    tags = list(getattr(info, "tags", []) or [])
    lic = next((t.split(":", 1)[1] for t in tags if t.startswith("license:")), "unknown")
    report = {
        "gate": "G2-PADDLE-SCREEN-FAIR",
        "dev_docs_cohort": len(cohort),
        "cohort_ids": [r["document_id"] for r in cohort],
        "paddleocr_vl_18_hf": {"sha": getattr(info, "sha", "unknown"), "license": lic, "gated": bool(getattr(info, "gated", False))},
        "pp_ocr_v5": _eval_pp_ocr_v5(cohort_file),
        "paddleocr_vl_18": _eval_paddleocr_vl(cohort_file),
        "elapsed_seconds": round(time.perf_counter() - t0, 2),
        "elapsed_gpu_hours": round((time.perf_counter() - t0) / 3600.0, 4),
    }
    rp = OUT_DIR / "paddle_screening_report.json"
    rp.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    (OUT_DIR / "manifest.sha256").write_text(f"{hashlib.sha256(rp.read_bytes()).hexdigest()}  {rp.name}\n", encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
