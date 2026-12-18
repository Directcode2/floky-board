(module ;; lateralus_module
  (import "env" "ltl_http_get" (func $ltl_http_get (param $url_ptr i32) (result i32)))
  (import "env" "ltl_println_str" (func $ltl_println_str (param $ptr i32) ))
  (import "env" "ltl_println_f64" (func $ltl_println_f64 (param $val f64) ))
  (import "env" "ltl_println_i64" (func $ltl_println_i64 (param $val i64) ))
  (memory (export "memory") 1)
  (data (i32.const 64) "\48\65\6c\6c\6f\20\66\72\6f\6d\20\77\61\73\6d\00")
  (data (i32.const 80) "\68\74\74\70\73\3a\2f\2f\65\78\61\6d\70\6c\65\2e\63\6f\6d\00")
  (data (i32.const 100) "\64\6f\6e\65\00")
  (func $main (export "main")  (result i64)
    i32.const 64
    call $ltl_println_str
    i32.const 80
    call $ltl_http_get
    drop
    i32.const 100
    call $ltl_println_str
    i64.const 0
    return
  )
)