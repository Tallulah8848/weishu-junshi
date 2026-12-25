# 快速引擎

站位彩排要把每套摆法真打一遍。`field.exe` 是干这个的：一行 JSON 进（一场战斗的全部参数），一行 JSON 出（漏几个怪、谁打了首领多少、谁倒了）。

战斗规则不是这里写的，是 [alpha-ark](https://github.com/Archettto/alpha-ark) 的 Rust 引擎（GPL-3.0-or-later，提交 `9e544c74`）：它按真客户端的资源和两百场真机首领战修过几十条规则。这里只有两样东西：

- `field.rs`：把那个引擎包成「给一场局面、打一场」的小程序。
- `boss-drone.patch`：一行改动，假想敌「胄」的无人机扣血也受单次 30 万的限制。

比原来用的 JavaScript 引擎快很多，同样的时间能多试五到七倍的摆法。没有它也能用，军师会自动退回原来的引擎。

`field.exe` 由 GitHub 自动编译，过程在 [`.github/workflows/engine.yml`](../.github/workflows/engine.yml)，编好的放在 Releases 里，`安装.py` 会自己下载。想自己编（要装 [Rust](https://rustup.rs/)，十几分钟）：

```bash
git clone https://github.com/Archettto/alpha-ark && cd alpha-ark && git checkout 9e544c743fcc74f339f7a9cd61cbb4261a2d5eed
git apply ../weishu-junshi/engine/boss-drone.patch
cp ../weishu-junshi/engine/field.rs engine/src/bin/
cd engine && CARGO_PROFILE_RELEASE_LTO=thin CARGO_PROFILE_RELEASE_CODEGEN_UNITS=16 cargo build --release --bin field
cp target/release/field.exe ../../weishu-junshi/engine/
```
