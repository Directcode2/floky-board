import sys
sys.path.insert(0, r"D:\BOUNTY-BROKER-2\work\lateralus-lang")
from pathlib import Path
from lateralus_lang.compiler import Compiler, Target
src = Path(r"D:\BOUNTY-BROKER-2\work\lateralus-lang\stdlib\units.ltl").read_text(encoding="utf-8")
r = Compiler().compile_source(src, target=Target.PYTHON, filename="units.ltl")
print("ok:", r.ok)
for e in (r.errors or [])[:5]:
    print("err:", e)
