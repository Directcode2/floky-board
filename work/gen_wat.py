import sys
sys.path.insert(0, r"D:\BOUNTY-BROKER-2\work\lateralus-lang")
from lateralus_lang.codegen.wasm import compile_to_wasm

src = 'fn main() {\n  println("Hello from wasm")\n  http_get("https://example.com")\n  println("done")\n}\n'
wat = compile_to_wasm(src).to_wat()
open(r"D:\BOUNTY-BROKER-2\work\test.wat", "w", encoding="utf-8").write(wat)
print("wat bytes", len(wat))
