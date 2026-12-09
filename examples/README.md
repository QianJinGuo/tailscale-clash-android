# 示例文件（全部为假数据，仅演示用法）

| 文件 | 是什么 | 对应的命令 |
|---|---|---|
| `original.example.yaml` | 一份典型的个人 Clash 配置（2 个节点、1 个分组、4 条规则） | `--in` |
| `peers.example.txt` | `peer_rules.py --ips` 生成的设备地址清单 | `--peers` |
| `key.example.txt` | Tailscale auth key（假的） | `--auth-key-file` |

用它们试跑：

```bash
python3 scripts/make_config.py --in examples/original.example.yaml --out /tmp/merged.yaml \
    --hostname my-phone --auth-key-file examples/key.example.txt --peers examples/peers.example.txt
cat /tmp/merged.yaml
```

生成的文件含"密码/密钥"（这里是假的），仍然会设成 600 权限——好习惯别破坏。
