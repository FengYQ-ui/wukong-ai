# 基于 AI 智能体的悟空 CRM 智能化改造

面向销售人员的对话式 CRM 工作台：用自然语言管理线索和客户，在操作失败时携带已填信息返回原系统继续处理。

## 1. 产品目标

销售人员在录入线索、转化客户和维护资料时，需要反复寻找菜单、填写表单、核对结果。本项目在悟空 CRM 之上增加一个对话入口，将这些操作串联起来。

本次聚焦三个体验目标：

- **减少操作步骤**：通过一句话发起业务任务，由系统组织接口调用。
- **减少重复输入**：支持多轮补充信息，失败后保留已填写内容。
- **让结果可核对**：展示执行反馈与业务记录，并提供原 CRM 页面入口。

## 2. 核心场景

### 场景一：新增线索 → 转化客户

> “新增一条线索，名称是成都演示公司，并转成客户。”

工作台识别名称及可选信息，调用线索创建工具，再使用 CRM 原生转化接口生成客户。用户可以查看结果，并到原 CRM 核对记录。

### 场景二：字段错误 → 修正提示 → 返回 CRM

> “新增客户，名称是成都演示公司，邮箱填 bad-email，原样提交。”

MCP 校验发现邮箱格式错误，返回原因和修正提示。工作台提供携带上下文的页面入口，用户回到原 CRM 后核对已填信息、修正字段并继续保存。

### 日常管理

支持客户与线索的新增、查询、修改、删除和列表检索。对话支持追问与补充信息；表单提供即时字段提示；删除提供风险提示、确认与取消流程。

## 3. 方案设计

```mermaid
flowchart TD
    U[销售用户] --> W[对话工作台]
    W --> O[业务编排层：上下文与规则]
    O <-->|意图理解与工具选择| L[远程大模型 API]
    O <-->|工具发现与调用| M[MCP 服务：11 个工具]
    M <-->|原生业务接口| C[悟空 CRM]
    O -->|执行结果| W
    W -->|失败提示与上下文跳转| P[原 CRM 页面：人工继续处理]
```

**交互层**提供对话、表单和结果展示。多轮对话用于补充信息、延续任务，表单用于直接录入和核对。

**编排层**采用规则与模型结合的方式：明确的确认、取消和部分字段操作由规则处理，其余请求将工具定义与对话上下文提供给模型，由模型选择工具并组织参数。

**工具层**使用 MCP 将 CRM 能力封装为结构化工具。工作台通过 stdio 连接 MCP 服务，工具通过 HTTP 调用 CRM 原生接口，业务数据与权限规则由 CRM 管理。

**失败处理**将校验结果转成用户可执行的下一步，并携带已填信息返回对应页面，连接自动化操作与人工处理。

### MCP 工具覆盖

| 业务对象 | 工具 |
| --- | --- |
| 线索管理 | `create_lead`、`get_lead`、`update_lead`、`delete_lead` |
| 客户管理 | `create_customer`、`get_customer`、`update_customer`、`delete_customer` |
| 列表查询 | `list_records` |
| 字段与下拉选项 | `get_field_definitions` |
| 线索转客户 | `convert_lead_to_customer` |

## 4. 运行方式

环境：Windows、Docker Desktop、Python 3.10 及以上；确保 `docker compose` 可用。模型通过兼容 OpenAI Chat Completions 的远程 API 接入。

**启动 CRM**

在仓库根目录执行：

```powershell
docker compose -f deploy/docker-compose.yml up -d
```

打开 [悟空 CRM](http://127.0.0.1:8088/)，完成首次初始化与账号设置。初始化所需序列号按上游项目说明获取。

**安装并启动工作台**

```powershell
cd mcp-server
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\configure.cmd
.\configure_model.cmd
.\start_workbench.cmd
```

- `configure.cmd`：配置 CRM 登录授权。
- `configure_model.cmd`：配置模型供应商地址、模型名称和 API Key。
- 工作台地址：[http://127.0.0.1:8091/](http://127.0.0.1:8091/)。
- 授权信息分别保存在本机 `.env` 和 `model.env`，已配置 Git 忽略规则。

CRM 基于 [WukongCRM-11.0-JAVA](https://github.com/WuKongOpenSource/WukongCRM-11.0-JAVA)，参考源码提交为 `1fa4ec2fdf727111eca73ef4c94dfbb7712c83bb`。部署配置挂载本仓库的 mapper DTD 修复包，以本地文件替代启动时的远程 DTD 请求。

