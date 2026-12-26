"""run_pipeline.py – Chạy toàn bộ pipeline từ đầu đến cuối."""
import argparse, sys, io
from pathlib import Path

# Force UTF-8 stdout (Windows default is cp1252 which can't print unicode)
if sys.stdout.encoding and sys.stdout.encoding.lower() not in ("utf-8", "utf8"):
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

sys.path.insert(0, str(Path(__file__).parent))

def main():
    ap = argparse.ArgumentParser(description="DT098 full pipeline")
    ap.add_argument("--quick", action="store_true", help="Reduced grid for quick test")
    ap.add_argument("--skip-eda", action="store_true", help="Skip EDA step")
    ap.add_argument("--real-data", default=None,
                    help="Thư mục chứa UNSW-NB15_1..4.csv (bỏ trống = dữ liệu synthetic)")
    args = ap.parse_args()

    print("=" * 55)
    print("  DT098 – Differential Privacy for Security Log Stats")
    print("=" * 55)

    if not args.skip_eda:
        print("\n[1/5] EDA & Threat Model...")
        from eda import main as run_eda
        run_eda(args.real_data)

    print("\n[2/5] Running experiments (125 runs)...")
    from experiments import main as run_exp
    run_exp(quick=args.quick, real_data_dir=args.real_data)

    print("\n[3/5] Computing evaluation metrics...")
    from evaluation import main as run_eval
    run_eval()

    print("\n[4/5] Generating plots...")
    from plots import main as run_plots
    run_plots()

    print("\n[5/5] Done.")
    print("  results/summary/       ← tables + plots")
    print("  results/summary/plots/ ← 9 PNG figures")
    print("  results/raw/           ← 125 raw JSON artifacts")
    print("  data/manifest.json     ← checksum + provenance")
    print("  report/DT098_Report.md ← full report")

if __name__ == "__main__":
    main()
