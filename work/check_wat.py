import sys
sys.path.insert(0, r"D:\BOUNTY-BROKER-2\work\lateralus-lang")
from lateralus_lang.codegen.wasm import compile_to_wasm

src = 'fn main() {\n  println("Hello\\nWorld")\n  http_get("https://example.com")\n}\n'
print(compile_to_wasm(src).to_wat())
