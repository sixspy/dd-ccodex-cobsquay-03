# cobsquay（44）

**所属领域**：系统与存储  
**子方向**：畸形字节流对抗编解码 · 港口吊具遥测  
**帧机理**：COBS + SLIP 字节填充（`END=0xC0`，`ESC=0xDB`，非嵌套 TLV）

## 功能页

登录、吊次遥测投喂、填充帧沙箱、正式吊次册、拒帧廊、线速稳定板。

默认值班账号：`quay01` / `quay01`。

## 刀3 主链路：双END空帧禁计有效吊次

两枚 END 贴在一起是空吊，不是有效吊次。当班路径选定后不许改口，
空帧记账只留一种：

- **甲路径**：空帧丢弃，正式吊次册零增，不进拒帧廊。
- **乙路径**：空帧进拒帧廊草稿，裁定前有效吊次停住不加一，
  裁定后一次记成无效，不得晋升为正式吊次。

接口：`/api/hoist/empty-frame/{sample,policy,ingest,adjudicate,status,events}`，
样本 `QY-END-EMPTY-03`（丙三泊位 · 集装箱深槽）。空帧计数面、有效吊次册面、
廊面三面同源一致由 `status` 裁定；风暴压测见
`tests/test_empty_frame_storm.py` 与 `scripts/stress_empty_storm.py`。

## 本地开发

```bash
cd projects/44-cobsquay
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
set COBSQUAY_DB=data/cobsquay.sqlite
set PYTHONPATH=backend
.venv\Scripts\uvicorn cobsquay.app:app --reload --port 14811
```

浏览器访问：<http://127.0.0.1:14813/>

## 容器一键起

```bash
docker compose up -d --build
```

服务映射端口 **14811**，SQLite 卷挂载至 `/app/data/cobsquay.sqlite`。

## 测试

```bash
set PYTHONPATH=backend
pytest -q
python scripts/count_loc.py
```

## 环境变量

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `COBSQUAY_DB` | `data/cobsquay.sqlite` | SQLite 路径 |
| `COBSQUAY_SESSION_SECRET` | 开发缺省值 | 登录令牌 HMAC 密钥 |

十五刀说明见 [CUTS.md](./CUTS.md)。