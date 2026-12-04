# 交接说明

> 这份文件写给**接手这个项目的人**（也可能是三个月后忘了细节的我自己）。
> 想知道"它是什么、现在什么状态、怎么跑、哪些坑已经踩过"，看这一份就够了。
> 深度设计论证在 `docs/`，日常操作在 `RUN-FIRST.md`，历史决策在 `README.md`。

---

## 1. 一句话

一个**单机**的衣橱组合优化器：把「26℃穿衣法则」变成能算的模型，
用最少的衣服搭出最多的组合，并在掏钱买下一件之前算出它值不值。

**数据只在这台电脑上**（一个 SQLite 文件 + 一个图片目录），不联任何账号体系。
唯一的外部请求是天气，直连 open-meteo 公开接口，**不需要任何 Key**。

---

## 2. 三分钟跑起来

```bash
python -m pip install -r requirements.txt
python scripts/serve.py          # 或 Windows 双击 start.bat
# → http://127.0.0.1:8077
```

第一次启动会**自动建库**，不需要任何配置文件。衣橱是空的，
去 `/wardrobe` 拖照片进来就能开始。

没有配模型（`llm.json` 不存在）也能用：识别降级为手动选槽位，推荐引擎是纯规则的。

---

## 3. 目录地图

| 路径 | 是什么 | 能不能动 |
| --- | --- | --- |
| `app/` | 后端。`models.py` 是单品 Schema，`state.py` 管 SQLite 状态，`routes/` 按领域拆路由，`main.py` 组装入口，`engine/graph.py` 是组合图，`outfits.py` 是推荐 | 核心 |
| `web/` | 前端。7 个页面 + `css/app.css`（全站共用一份样式）+ `js/api.js` | 核心 |
| `tests/` | 隔离单元测试（`unittest`，覆盖 Schema 一致性、SQLite 状态、按需落库、图片清理等） | 核心 |
| `scripts/` | 启停、自检、发布、备份等工具。**`scripts/run_tests.py` 为统一测试入口** | 核心 |
| `docs/` | 设计文档、算法流程、界面版本、对话实录 | 只读参考 |
| `data/` | **运行时状态**：数据库、照片、各种 json 状态。**不进 git** | 会被程序写 |
| `llm.json` | 模型配置，**含明文 Key**。**不进 git** | 见第 5 节 |
| `gate.json` | 云端口令。**不进 git** | 见第 5 节 |
| `dist/` | 分享包产物（zip）。不进 git | 可删，可重生成 |
| `tools/` | Windows 安装包（Tailscale）。不进 git | 可删 |

---

## 4. 不可动摇的几条（改之前先读完理由）

这几条是踩过坑之后固化下来的，改之前至少读一下 `README.md` 里对应的"为什么"。

1. **主指标是「核心组合数」** = 最外层上装 × 下装 × 鞋。
   叠穿变体另算。层数一变套数是乘出来的，拿总路径数当指标会造出假繁荣。
2. **温度过滤在候选生成阶段做**，不许在候选里埋温度阈值。
3. **空态必须自证**：排不出来时要**点名缺哪一层**，不能只说"没搭配"。
4. **会不会太热只看最外层上装**；被盖住的层不参与判定；下半身不进保暖加总。
5. **多天排布顺序不能反**：候选池 → 贪心 → **先修贴身层** → 试删 → 重排 → 再修一次。
   反了的话"少带件"完全不会发生，而页面一切正常（静默失败）。
6. **任何"必须不出现"的语义都不能拿 `avoid_ids` 凑合**——它只是打分罚分。
   要真排除就用 `exclude_sets`（组合级）或 `avoid`（单品级）。

---

## 5. 密钥与配置：**不在仓库里，要自己配**

仓库里**故意没有**这两个文件。它们属于"这台机器的私事"：

### `llm.json`（模型配置，含明文 Key）

```
项目根/llm.json
```

字段：`provider` / `kind` / `base_url` / `model` / `api_key` / `timeout` / `enabled` / `no_think`。
去 `/settings` 页面填，页面会替你写这个文件。

> ⚠️ 这个文件**含明文 Key**。它有两个身份：
> ① 本机开发时是配置；② 发布到云上时**必须跟着源码走**（否则云上没有 Key、也不报错，
> 只是识别功能静默失效）。所以它放在**项目根**，不在 `data/`。

### `gate.json`（云端口令）

```
python scripts/set_gate_password.py          # 随机生成
python scripts/set_gate_password.py --show   # 看当前
python scripts/set_gate_password.py --set X  # 设成 X
python scripts/set_gate_password.py --off    # 关掉
```

**本机默认免密**（`start.bat` 带 `CLOSET_GATE=off`），因为坐在自己电脑前不该被自己的门拦。
**云上必须要有** —— `stage_deploy.py` 会拒绝在没有 `gate.json` 时发布。

---

## 6. 数据在哪 / 怎么备份 / 怎么迁移

全部在 `data/`（云端部署时以云端 `data/` 为单一数据源）：

```
data/closet.db      所有衣服、搭配、反馈 + settings 状态（prefs/laundry/kit/avoid/feel，SQLite 单库）
data/images/        照片（原图 + 归一化后的；支持安全孤儿清理）
```

> 兼容提示：`prefs.json / laundry.json / kit.json / avoid.json / feel.json` 若仍存在，会在首次读取时自动迁移进 `closet.db` 的 `settings` 表；之后状态统一落在库里，手机与云端备份只需保住 `closet.db` + `images/`。

**备份**：`GET /api/backup`（云上要过口令），或直接拷 `data/`。
**迁移**：整个 `data/` 拷到新机器同一个位置即可，其余都是代码。

> ⚠️ 不要用裸 `sqlite3.connect` 改应用的库，走 `db.delete_item()` 之类的正规入口。

---

## 7. 发布到云端（三步，顺序不能错）

```bash
python scripts/stage_deploy.py stage     # 把 data/ 等挪到项目旁（默认不带 data）
#    ... 在这里执行发布动作 ...
python scripts/stage_deploy.py restore   # 必须执行，哪怕发布失败
```

- **默认不带 `data/`**：云上有它自己那份，带着本机 data 发布 = **顶掉手机上改的东西**。
- `--with-data` 只在"云上那份丢了、要拿本机备份推回去"时用。
- ⚠️ **手机打的是云端那份**。本机改完不重新发布，手机上看到的还是旧页面。

---

## 8. 自检：19 个 Python + 6 个前端检查

```bash
# 需要服务在跑的那几个（先起服务）
python scripts/test_delete.py     # 删衣服的级联
python scripts/apitest.py         # 接口契约
node scripts/checkform.mjs        # 表单/页面交互（桩驱动，不打真实库）
node scripts/checkmobile.mjs      # 手机布局：点击区、字号、"洗了"对齐
node scripts/checkcross.mjs       # 跨页一致性
node scripts/checkhist.mjs        # 历史/时间轴
node scripts/checkthick.mjs       # 厚度显示

# 统一隔离自检（推荐一键全跑）
python scripts/run_tests.py

# 自己起临时环境的单项脚本
python scripts/test_kit.py
python scripts/test_dislike.py
python scripts/test_today_ux.py
python scripts/test_gate.py test_backup test_config ...
```

**约定**：跑之前先删旧的 `*.out.txt`；**跑测试期间不要重启服务**
（会把请求断在半路，页面 boot 失败 → 出现假红）。

---

## 9. 已知问题（诚实清单）

| 问题 | 状态 | 说明 |
| --- | --- | --- |
| `checkform` 的两条"分段旅行"断言 | 依赖网络 | 需要能取到目的地天气。取不到时 `/api/plan` 返回 `ok:false`，页面不渲染结果，断言必红。**不是代码问题** |
| `checkcross` 的"时间轴"断言 | 同上 | 天气取不到 → 时间轴画不出来 |
| 图片抠图标准化 | 未做 | 现在是裁边 + 4:5 归一化，没有去背景 |
| 分级推荐（按场合细分） | 未做 | `occasion` 只有粗粒度几档 |

> 判断"是不是代码问题"的最快办法：同时跑一次 `curl` 和一次
> `python -c "import urllib.request; urllib.request.urlopen(...)"`。
> 如果 curl 通、Python 不通，就是本机出网链路（代理/Clash）的问题，别去改代码。

---

## 10. 如果你要把它改成自己的

1. 先跑起来，去 `/wardrobe` 录 15 件以上——**少于 15 件时推荐质量会明显差**，那是数据量问题不是 bug。
2. 去 `/settings` 配模型（可选，不配也能用）。
3. 把 `data/prefs.json` 的 `comfort` 调到符合你体感的数值（默认 22，越大越怕冷）。
   之后穿完点「偏冷 / 偏热」，它会自己慢慢校准。
4. **别改**第 4 节那几条。那些不是风格偏好，是塌过的坑。

---

## 11. 交接检查表

- [ ] `python -m pip install -r requirements.txt` 通过
- [ ] `python scripts/serve.py` 起得来，首页 200
- [ ] `/wardrobe` 能录入、能出图
- [ ] 19 + 6 项自检里，除了第 9 节那两条网络相关的，其余全绿
- [ ] 知道 `data/` 在哪、怎么备份
- [ ] 知道 `llm.json` / `gate.json` 不在仓库里，要自己配
