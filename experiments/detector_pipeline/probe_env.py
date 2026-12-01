import sys

print("python", sys.version.split()[0], "|", sys.executable)
for name in ("numpy", "torch", "transformers", "pymupdf"):
    try:
        mod = __import__(name if name != "pymupdf" else "fitz")
        print(f"{name:<14} ok      {getattr(mod, '__version__', '?')}")
    except Exception as exc:
        print(f"{name:<14} FAIL    {type(exc).__name__}: {exc}")
try:
    import torch

    print("cuda available:", torch.cuda.is_available())
    print("torch file:", torch.__file__)
except Exception:
    pass
