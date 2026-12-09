#!/usr/bin/env bash
# clash_api.sh — 经 adb 调用手机上 Clash Meta 的诊断接口 (外部控制 API), 原样打印返回内容。
#
# 用法:
#     CLASH_SERIAL=<adb 序列号> CLASH_SECRET=<外部控制密钥> ./clash_api.sh '/rules'
# 可选环境变量:
#     CLASH_ADDR=127.0.0.1:9090                 接口地址 (默认值)
#     CLASH_TIMEOUT=10                          超时秒数 (默认 10)
#     CLASH_METHOD=PUT CLASH_BODY='{"name":"x"}'  需要 PUT / POST 时使用
# 例:
#     CLASH_METHOD=PUT CLASH_BODY='{"name":"节点名"}' ./clash_api.sh '/proxies/分组名'
#     ./clash_api.sh '/dns/query?name=probe-check.ts.net&type=A'
#
# 密钥只从环境变量读取, 不会出现在本脚本的输出里 (但会短暂出现在两台机器的进程列表中, 用完即止)。
set -euo pipefail

ep="${1:?用法: CLASH_SERIAL=<adb 序列号> CLASH_SECRET=<密钥> clash_api.sh <endpoint, 例如 /rules>}"
ep="${ep#/}"  # 地址里只留一个斜杠: 多一个斜杠接口会返回 404
serial="${CLASH_SERIAL:?请设置 CLASH_SERIAL}"
secret="${CLASH_SECRET:?请设置 CLASH_SECRET}"
addr="${CLASH_ADDR:-127.0.0.1:9090}"
timeout="${CLASH_TIMEOUT:-10}"
method="${CLASH_METHOD:-GET}"

# endpoint 用单引号包住交给手机上的 shell, 否则地址里的 & 会被它当成后台运行符
if [ -n "${CLASH_BODY:-}" ]; then
    remote="curl -s -m $timeout -X $method -H 'Authorization: Bearer $secret' -H 'Content-Type: application/json' -d '$CLASH_BODY' '$addr/$ep'"
else
    remote="curl -s -m $timeout -X $method -H 'Authorization: Bearer $secret' '$addr/$ep'"
fi
adb -s "$serial" shell "$remote"
