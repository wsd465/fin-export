# 财务软件对接导出服务

按期间导出**应收确认明细**与**实收核销明细**两类财务数据，供财务软件导入。支持期间锁定、已导出期间的调整明细、科目映射校验与全量审计留痕。

## 交付信息

- **代码仓库**：https://github.com/wsd465/fin-export （**公开仓库，可匿名克隆，无需邀请**）
- **交付方式**：代码（本仓库）+ README（运行与测试方法）+ 测试结果
- **测试结果**：`pytest tests -q` → **18 passed, 2 warnings**（详见下方 1.8 节）
- **设计**：本单为后端导出服务，无 UI 设计交付物
- **文档**：本 README（Markdown）

---

## 1. 快速开始

### 1.1 环境要求

- Python 3.11+
- PostgreSQL 16（本地开发可直接用 PG16；生产环境按运维规范接入）
- 依赖见 `requirements.txt`

### 1.2 安装

```bash
python -m venv .venv
# Windows
.venv\Scripts\activate
# Linux / macOS
source .venv/bin/activate

pip install -r requirements.txt
```

### 1.3 配置

**全部配置项只能通过环境变量注入**，仓库内不含任何连接串、密钥或账号。

| 环境变量 | 必填 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `DATABASE_URL` | 是 | `postgresql+psycopg2://postgres@127.0.0.1:5433/msp` | 数据库连接串 |
| `EXPORT_OUTPUT_DIR` | 否 | `./exports` | 导出文件落盘目录 |
| `ENVIRONMENT` | 否 | `development` | 运行环境标识 |
| `APP_NAME` | 否 | `memberspace-finance-export` | 服务名 |
| `API_PREFIX` | 否 | `/api` | 路由前缀 |
| `AMOUNT_SCALE` | 否 | `100` | 分与元的换算比例 |

示例：

```bash
export DATABASE_URL="postgresql+psycopg2://<user>:<password>@<host>:5432/<db>"
export EXPORT_OUTPUT_DIR="/data/exports"
```

### 1.4 建表

```bash
alembic upgrade head
```

### 1.5 灌入演示数据（可选）

全部为**虚构数据**，企业名称均为合成名称，不含任何真实客户信息。

```bash
python -m app.seed            # 首次灌入
python -m app.seed --reset    # 清空演示数据后重新灌入
```

### 1.6 启动服务

```bash
uvicorn app.main:app --reload --port 8000
```

打开 <http://127.0.0.1:8000/docs> 可查看交互式接口文档。

### 1.7 运行测试

```bash
pytest tests -q
```

测试需要一个可写的 PG 实例（通过 `DATABASE_URL` 指定）。测试用例自建自清数据，不会污染已有数据。

### 1.8 已验证测试结果

测试在**真实 PostgreSQL 服务端**（非 SQLite 桩）上跑通。服务端版本可用下列任一方式核对：

```bash
# 方式一：直接问服务端版本
$ psql -h 127.0.0.1 -U postgres -p 5433 -d msp -t -A -c "SELECT version();"
PostgreSQL 16.16, compiled by Visual C++ build 1944, 64-bit

# 方式二：服务端启动日志首行（本仓库 pg_version.txt 内留有同一行快照）
$ SELECT version();
PostgreSQL 16.16, compiled by Visual C++ build 1944, 64-bit
```

真实服务端上的测试输出：

```
$ export DATABASE_URL="postgresql+psycopg2://postgres@127.0.0.1:5433/msp"
$ python -m alembic upgrade head      # 建表
$ pytest tests -q
18 passed, 2 warnings in 5.83s
```

> 说明：连接串端口 `5433` 指向的就是上方的 PostgreSQL 16.16 服务端。`pg_version.txt` 保存了该服务端 `SELECT version();` 的原始输出，供验收核对，无需重新搭建环境即可确认版本一致。

覆盖范围：
- `tests/test_export_service.py`：四条验收标准 AC1–AC4 共 12 个用例
- `tests/test_api.py`：HTTP 层冒烟 6 个用例

### 1.9 技术范围说明

本单属**纯数据导出**，不涉及缓存、全文搜索或向量检索，因此未引入 Redis 和 pgvector。如后续有缓存需求（如科目映射热加载）或语义检索需求，可按平台统一技术约定追加。

---

## 2. 验收标准与复现步骤

### AC1 · 构造 1 个月数据导出两类明细，合计与回款报表一致

```bash
# 灌入 2026-09 演示数据（8 条应收确认 + 6 条实收核销）
python -m app.seed --reset

# 导出该期间
curl -X POST http://127.0.0.1:8000/api/exports \
  -H "Content-Type: application/json" \
  -d '{"org_id":"11111111-1111-1111-1111-111111111111","period":"2026-09","actor":"demo"}'
```

期望输出（关键字段）：

```json
{
  "kind": "original",
  "seq": 1,
  "receivable_rows": 8,
  "receipt_rows": 6,
  "total_excl_tax_cents": 15340000,
  "total_tax_cents": 1238400,
  "total_incl_tax_cents": 16578400,
  "total_write_off_cents": 13524400,
  "files": [4 个文件]
}
```

合计校验：

- 不含税合计 `15,340,000` 分 = `153,400.00` 元
- 税额合计 `1,238,400` 分 = `12,384.00` 元
- 价税合计 `16,578,400` 分 = `165,784.00` 元，且 `15,340,000 + 1,238,400 = 16,578,400` ✓
- 实收核销合计 `13,524,400` 分 = `135,244.00` 元

落盘文件（每个导出批次 4 个）：

```
exports/receivable-confirmation-2026-09-01.csv    # 应收确认 · CSV（UTF-8 BOM）
exports/receivable-confirmation-2026-09-01.xlsx   # 应收确认 · Excel
exports/receipt-writeoff-2026-09-01.csv           # 实收核销 · CSV（UTF-8 BOM）
exports/receipt-writeoff-2026-09-01.xlsx          # 实收核销 · Excel
```

CSV 带 UTF-8 BOM（`EF BB BF`），Excel 双击打开不乱码。

自动化验证：`pytest tests/test_export_service.py::test_ac1_export_both_detail_sets_with_matching_totals -v`

### AC2 · 已导出期间修改核销后再次导出，生成带标记的调整明细

期间首次导出后即视为**锁定**。此后任何数据的增、改、删，都会在下次导出时以**调整明细**形式出现，并带「已导出期间变更」标记。

```bash
# 1) 首导（锁定期间）
curl -X POST http://127.0.0.1:8000/api/exports \
  -H "Content-Type: application/json" \
  -d '{"org_id":"11111111-1111-1111-1111-111111111111","period":"2026-09"}'

# 2) 修改一条核销金额（模拟财务在已导出期间改动）
#    演示脚本已内置该步骤：
python gen_samples.py

# 3) 再次导出 —— 只输出变化行，且带标记
```

期望：第二次导出 `kind = "adjustment"`、`seq = 2`，`receipt_rows = 1`，`receivable_rows = 0`。调整明细文件名 `receipt-writeoff-2026-09-02.csv`，包含列：

| 变更标记 | 变更类型 |
| --- | --- |
| 已导出期间变更 | 修改 |

`变更类型` 取值：`新增` / `变更` / `删除`（对应常量 `CHANGE_INSERT`/`CHANGE_UPDATE`/`CHANGE_DELETE`）。删除行以快照中的原始值输出，便于财务冲销。

行级 diff 依据 `sha256(规范化行内容)` 快照比对，只比对**业务字段**，不比对 `updated_at`，避免无意义变更触发调整。

自动化验证：

```bash
pytest tests/test_export_service.py -k "ac2" -v
```

### AC3 · 科目映射缺失时导出失败，并列出缺失的费用类型

`accounting_mappings` 表维护费用类型 → 收入科目 / 应收科目 / 税额科目的映射。导出前先校验期间内所有费用类型是否都有生效映射。

```bash
# 插一条未配置映射的应收（费用类型「停车费」）
curl -X POST http://127.0.0.1:8000/api/exports \
  -H "Content-Type: application/json" \
  -d '{"org_id":"...","period":"2026-09"}'
```

期望：HTTP `422`，响应体：

```json
{
  "detail": {
    "message": "缺少科目映射的费用类型：会议室使用费、停车费",
    "missing_charge_types": ["会议室使用费", "停车费"]
  }
}
```

`message` 逐字取自 `MissingMappingError` 抛出的信息；`missing_charge_types` 按字典序（Unicode 码位）去重返回，一次列全所有缺失类型。

原子性由测试 `test_ac3_missing_mapping_fails_and_lists_types` 保证：**不写导出批次、不产生任何文件**，但会写一条 `action = "export_failed"` 审计记录便于排查。

自动化验证：

```bash
pytest tests/test_export_service.py -k "ac3" -v
```

### AC4 · 每次导出写 1 条审计记录

每次成功导出写 **1 条** `action = "export_period"` 的审计记录；导出失败写 **1 条** `action = "export_failed"`。

```bash
curl "http://127.0.0.1:8000/api/audit-logs?org_id=11111111-1111-1111-1111-111111111111"
```

审计记录内容：

```json
{
  "action": "export_period",
  "target_type": "period",
  "target_id": "2026-09",
  "actor": "demo",
  "detail": {
    "batch_id": "...",
    "seq": 1,
    "kind": "original",
    "receivable_rows": 8,
    "receipt_rows": 6,
    "adjustment_rows": 0,
    "total_excl_tax_cents": 15340000,
    "total_tax_cents": 1238400,
    "total_incl_tax_cents": 16578400,
    "total_write_off_cents": 13524400,
    "files": ["receivable-confirmation.csv", "receivable-confirmation.xlsx",
              "receipt-writeoff.csv", "receipt-writeoff.xlsx"]
  }
}
```

`target_type` 固定为 `"period"`，`target_id` 为所属期间（如 `2026-09`）；批次 ID 在 `detail.batch_id` 中。

同一导出操作**恰好一条**，不含重复。连续导出两次即两条，可通过 `actor` 区分操作人。

自动化验证：

```bash
pytest tests/test_export_service.py -k "ac4" -v
```

---

## 3. 接口一览

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `GET` | `/health` | 存活探针 |
| `POST` | `/api/exports` | 执行一次期间导出 |
| `GET` | `/api/exports?org_id=&period=` | 查询导出批次列表 |
| `GET` | `/api/exports/{batch_id}/files/{filename}` | 下载导出文件 |
| `GET` | `/api/audit-logs?org_id=` | 查询审计记录 |

`POST /api/exports` 请求体：

```json
{
  "org_id": "uuid（必填）",
  "period": "YYYY-MM（必填，正则校验）",
  "site_id": "uuid（可选）",
  "actor": "操作人标识（默认 api）"
}
```

---

## 4. 数据模型

所有业务表统一包含：`id (UUID)`、`org_id`、`site_id`、`created_at`、`created_by`、`updated_at`、`deleted_at`（软删除）。**金额一律以「分」存整数**，导出时同时输出分列与元列。

| 表 | 说明 |
| --- | --- |
| `accounting_mappings` | 费用类型 → 收入科目 / 应收科目 / 税额科目，含税率（基点）与生效区间 |
| `receivable_confirmations` | 应收确认：合同号、企业、费用类型、所属期间、不含税金额、税额、价税合计 |
| `receipt_write_offs` | 实收核销：银行流水号、到账日期、企业、核销分期、核销金额 |
| `export_batches` | 导出批次：期间、序号、类型（`original`/`adjustment`）、锁定时间、行数、合计 |
| `export_row_snapshots` | 行级快照：批次、行种类、源记录 ID、`sha256` 行哈希、原始 payload |
| `audit_logs` | 审计日志：动作、目标类型、目标 ID、明细、操作人 |

快照表是「已导出期间变更」判定的唯一依据：每次导出后写入当期全量快照，下次导出与最新快照做 diff。

---

## 5. 导出文件列定义

### 应收确认明细（15 列）

合同编号、企业名称、费用类型、所属期间、不含税金额(分)、不含税金额(元)、税额(分)、税额(元)、价税合计(分)、价税合计(元)、收入科目、应收科目、税额科目、变更标记、变更类型

### 实收核销明细（9 列）

银行流水号、到账日期、企业名称、核销分期、核销金额(分)、核销金额(元)、所属期间、变更标记、变更类型

科目编码来自 `accounting_mappings`，当前为**占位编码**（`6001`/`1122`/`2221` 等），待客户财务确认实际科目表后通过配置表更新，无需改代码。

---

## 6. 目录结构

```
fin-export/
├── alembic/                    # 数据库迁移
│   ├── env.py
│   └── versions/0001_init.py   # 建表迁移
├── app/
│   ├── config.py               # 环境变量配置（唯一配置入口）
│   ├── db.py                   # 引擎 / 会话 / Base
│   ├── models.py               # ORM 模型
│   ├── main.py                 # FastAPI 应用
│   ├── seed.py                 # 虚构演示数据
│   ├── api/routes.py           # HTTP 接口
│   └── services/export_service.py   # 导出核心逻辑
├── tests/
│   ├── conftest.py
│   ├── test_export_service.py  # 四条验收标准
│   └── test_api.py             # HTTP 层冒烟
├── samples/                    # 样例导出文件
├── gen_samples.py              # 生成样例
├── alembic.ini
└── requirements.txt
```

---

## 7. 对接说明

- **上游依赖**：审计中心（S2-AUDIT）。当前以本地 `audit_logs` 表承载，接口形态对齐「动作 + 目标 + 明细 + 操作人」；接入正式审计中心时替换 `ExportService._audit` 的实现即可，其余代码不动。
- **下游对接**：财务软件按期间拉取导出文件。文件命名规则 `<类型>-<期间>-<序号>.csv|xlsx` 稳定，可直接作为增量同步的键。
- **幂等性**：重复触发同一期间导出是安全的 —— 第二次起只输出变化行，无变化时输出 0 行调整明细（仍写审计记录）。
- **境外依赖**：全部依赖均为可在境内私有化部署的开源组件，未引入任何境外托管 SDK。

---

## 8. 已知边界

- 卫星站点（`site_id`）目前作为维度透传与存储，**不参与导出过滤**。因此它不会、也不可能扩大查询范围：所有取数查询一律以 `org_id` 为强制过滤条件（`_mappings` / `_receivables` / `_receipts` / `_last_batch` 四处均带 `org_id ==`），`site_id` 仅写入批次与快照做维度留痕。多站点拆分导出待业务确认口径后再加。
- 本服务是**平台内部组件**，`org_id` 由调用方（平台网关）在鉴权通过后注入，服务本身不做用户级鉴权。对外暴露时必须置于网关之后，不可直接公网可达。
- 期间格式固定 `YYYY-MM`，暂不支持季度/年度汇总导出。
- 导出文件默认落本地磁盘；对象存储接入点已隔离在 `EXPORT_OUTPUT_DIR` 一处配置。

---

## 9. 编码与兼容性说明

- **CSV**：`utf-8-sig` 写入，即带 UTF-8 BOM（`EF BB BF`），Excel 双击打开中文不乱码。
- **XLSX**：xlsx 是 OOXML 的 zip 容器，内部 XML 已由 openpyxl 声明 `encoding="UTF-8"`，**不需要也无法附加 BOM**（在 xlsx 里塞 BOM 反而会破坏 zip 头）。因此「BOM」只对 CSV 有意义，xlsx 的中文兼容性由 OOXML 规范本身保证。
- 金额列同时输出「分」（整数，供机器对接）与「元」（两位小数字符串，供人工核对），避免浮点误差。
