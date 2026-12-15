# DBERP 元素定位器库（自动化可用事实源）

> V5.16.3 实操沉淀（2026-10-01，admin-test 账号实测添加基础数据全程）。
> 所有选择器均真实验证过，可直接用于 Playwright 自动化脚本。
> 系统版本：DBERP V1.3 Release 260323，站点 https://erp.agentest.vip
> 2026-10-01 追加：商品分类 / 商品品牌 / 计量单位 / 商品 / 采购订单商品明细弹窗

## 通用约定

| 事项 | 说明 |
|------|------|
| 登录 | admin-test / admin123（管理员角色） |
| 表单 DOM | 全页**无 `<label>`**，字段标题=前置兄弟 `div.col-sm-12`（必填项文字带红色 `*`） |
| 必填标记 | 标题文字后 `*`；空提交时输入框下方红字「XX不能为空!」 |
| 下拉 | 原生 `<select class="form-control">`（采购订单页供应商/物流/付款方式均为原生 select，**非 select2**） |
| 提交按钮 | 页面顶部操作条和表单底部各有一个相同按钮，用 `.first()` 即可 |
| 提交成功 | 跳回对应列表页（URL 从 `/add` 变列表路由） |
| 登录态复用 | `outputs/u_1/0e5d5aff0eea/explore/storage_state.json` |

## 侧栏导航（原生 `<a href>`，SPA 路由可直接 goto）

| 菜单 | 路由 | 备注 |
|------|------|------|
| 首页 | `/home` | |
| 商品 | `/store-goods` | 基础数据 |
| 商品分类 | `/store-goods-category` | |
| **商品品牌** | `/store-brand` | 商品必填依赖 |
| **计量单位** | `/store-unit` | 商品必填依赖 |
| 仓库 | `/store-warehouse` | |
| **物流公司** | `/store-logistics` | 基础数据下 |
| 采购订单 | `/purchase-order` | |
| 采购订单-添加 | `/purchase-order/add` | |
| 销售订单 | `/sales-order` | |
| 客户 | `/customer` | |
| **供应商** | `/supplier` | 客户菜单下 |
| 供应商-添加 | `/supplier/add` | |
| 供应商分类 | `/supplier-category` | |
| 应付账款 | `/finance-payable` | |
| 系统设置 | `/admin-system` | |

侧栏菜单是折叠的（子菜单 `display:none`），**不要依赖点菜单展开**，直接 `page.goto(BASE + 路由)`。

## 物流公司

### 列表 `/store-logistics`
- 添加入口：`a:has-text("添加物流公司")`
- 表格数据：`tbody` 行内含名称/排序/操作

### 添加 `/store-logistics/add`
```python
page.locator('input[name="logisticsName"]').fill("顺丰速运")   # ★必填
page.locator('input[name="logisticsSort"]').fill("1")          # ★必填，默认 255
page.locator('button:has-text("保存物流公司信息")').first().click()
```
已有数据（2026-10-01 添加）：顺丰速运(1)、京东物流(2)、中通快递(3)

## 供应商分类

### 添加 `/supplier-category/add`
```python
page.locator('input[name="supplierCategoryCode"]').fill("SC-9008-1")   # ★必填（注意是第一个框！）
page.locator('input[name="supplierCategoryName"]').fill("电子元器件")   # ★必填
page.locator('input[name="supplierCategorySort"]').fill("1")            # ★必填，默认 255
page.locator('button:has-text("保存供应商分类")').first().click()
```
⚠ 坑：编码框是表单第一个输入框，别把名称填进编码框。
已有分类：SC-9008-1 电子元器件(1)、SC-9008-2 办公用品(2)

## 供应商

### 列表 `/supplier`
- 添加入口：`a:has-text("添加供应商")`

### 添加 `/supplier/add`
```python
# ★必填三项：
page.locator('select[name="supplierCategoryId"]').select_option(label="电子元器件")
page.locator('input[name="supplierName"]').fill("深圳华信电子有限公司")
page.locator('input[name="supplierCode"]').fill("S-9008-1")   # 预填 S-9008-N 自增，可改
# 选填：
page.locator('input[name="supplierContacts"]').fill("王强")
page.locator('input[name="supplierPhone"]').fill("13800000001")
page.locator('input[name="supplierTelephone"]').fill("0371-88888888")
page.locator('input[name="supplierEmail"]').fill("a@b.com")
page.locator('select[name="show_address_area"]').select_option(label="广东省")   # 省级联，选项含全部省份
page.locator('textarea[name="supplierAddress"]').fill("详细地址")
page.locator('input[name="supplierBank"]').fill("开户银行")
page.locator('input[name="supplierBankAccount"]').fill("开户行账号")
page.locator('input[name="supplierTax"]').fill("税号")
page.locator('input[name="supplierSort"]').fill("255")
page.locator('textarea[name="supplierInfo"]').fill("备注")
page.locator('button:has-text("保存供应商")').first().click()
```
已有供应商（2026-10-01 添加，手机号均为虚构测试数据）：
| 名称 | 编码 | 分类 | 联系人 | 手机 | 地区 |
|------|------|------|--------|------|------|
| 深圳华信电子有限公司 | S-9008-1 | 电子元器件 | 王强 | 13800000001 | 广东省 |
| 东莞精密五金厂 | S-9008-2 | 电子元器件 | 李敏 | 13800000002 | 广东省 |
| 郑州办公耗材批发行 | S-9008-3 | 办公用品 | 赵磊 | 13800000003 | 河南省 |

## 商品分类

### 列表 `/store-goods-category`
- 添加入口：`a:has-text("添加商品分类")`
- 列：分类名称(分类ID) / 分类编码 / 排序 / 操作

### 添加 `/store-goods-category/add`
```python
page.locator('input[name="goodsCategoryCode"]').fill("C-0795-1")   # ★必填，预填 C-0795-N 自增
page.locator('input[name="goodsCategoryName"]').fill("电子元器件")   # ★必填
page.locator('select[name="goodsCategoryTopId"]').select_option(label="===顶级分类===")  # 上级分类，默认顶级
page.locator('input[name="goodsCategorySort"]').fill("1")           # ★必填，默认 255
page.locator('button:has-text("保存商品分类")').first().click()
```
已有分类（2026-10-01 添加）：C-0795-1 电子元器件(1)、C-0795-2 办公用品(2)

## 商品品牌

### 列表 `/store-brand`
- 添加入口：`a:has-text("添加品牌")`
- 列：ID / 品牌名称 / 品牌编码 / 排序 / 操作

### 添加 `/store-brand/add`
```python
page.locator('input[name="brandCode"]').fill("B-9412-1")   # 预填 B-9412-N 自增
page.locator('input[name="brandName"]').fill("华信电子")    # ★必填
page.locator('input[name="brandSort"]').fill("1")          # ★必填，默认 255
page.locator('button:has-text("保存品牌")').first().click()
```
已有品牌（2026-10-01 添加）：B-9412-1 华信电子(1)、B-9412-2 办公优选(2)

## 计量单位

### 列表 `/store-unit`
- 添加入口：`a:has-text("添加计量单位")`

### 添加 `/store-unit/add`
```python
page.locator('input[name="unitName"]').fill("个")   # ★必填
page.locator('input[name="unitSort"]').fill("1")    # ★必填，默认 255
page.locator('button:has-text("保存计量单位")').first().click()
```
已有单位（2026-10-01 添加）：个、包、盒、台

## 商品 `/store-goods`

### 列表页
- 添加入口：`a:has-text("添加商品")`
- 列：ID / 商品名称 / 商品编号 / 商品规格 / 采购价格 / 建议售价 / 商品分类 / 商品品牌 / 库存
- 筛选表单（均在同一个 form，name 可用）：`start_id` `end_id` `goods_name` `goods_number` `goods_spec` `start_price` `end_price` `start_sales_price` `end_sales_price` `goods_category_id`(select) `brand_id`(select) `start_stock` `end_stock`

### 添加 `/store-goods/add`
```python
page.locator('input[name="goodsName"]').fill("贴片电阻 100Ω")        # ★必填
page.locator('input[name="goodsNumber"]').fill("G-0269-1")          # 预填 G-0269-N 自增
page.locator('input[name="goodsBarcode"]').fill("6901234500011")     # ★必填
# ⚠ input[name="goodsStock"] 是 readonly（库存由入库单产生），禁止 fill，否则 Playwright 超时
page.locator('select[name="goodsCategoryId"]').select_option(label="电子元器件")   # ★必填
page.locator('input[name="goodsRecommendPrice"]').fill("0.05")      # ★必填 建议售价
page.locator('select[name="brandId"]').select_option(label="华信电子")  # ★必填
page.locator('select[name="unitId"]').select_option(label="个")     # ★必填 基础单位
page.locator('input[name="goodsSpec"]').fill("0603 1%")             # 规格
page.locator('input[name="goodsSort"]').fill("1")                   # 排序，默认 255
page.locator('textarea[name="goodsInfo"]').fill("备注")              # 可选
page.locator('button:has-text("保存商品")').first().click()
```
副单位（可选，不填即可）：`extUnitId1~5`(select) + `extUnitIdNum1~5`(input，选了副单位才必填)

已有商品（2026-10-01 添加）：
| 编码 | 名称 | 条形码 | 分类 | 品牌 | 单位 | 规格 | 建议售价 |
|------|------|--------|------|------|------|------|---------|
| G-0269-1 | 贴片电阻 100Ω | 6901234500011 | 电子元器件 | 华信电子 | 个 | 0603 1% | 0.05 |
| G-0269-2 | 电解电容 470uF | 6901234500028 | 电子元器件 | 华信电子 | 个 | 16V 铝电解 | 1.20 |
| G-0269-3 | A4 复印纸 500张 | 6901234500035 | 办公用品 | 办公优选 | 包 | 70g A4 | 25.00 |
| G-0269-4 | 中性笔 0.5mm 黑 | 6901234500042 | 办公用品 | 办公优选 | 盒 | 12支/盒 | 2.50 |

## 采购订单-添加 `/purchase-order/add`（自动化主战场）

下拉选项已实抓（2026-10-01）：
```
select[name="supplierId"]   选项：选择供应商 | 深圳华信电子有限公司 - S-9008-1 | 东莞精密五金厂 - S-9008-2 | 郑州办公耗材批发行 - S-9008-3
select[name="logisticsId"]  选项：选择物流公司 | 顺丰速运 | 京东物流 | 中通快递
select[name="paymentCode"]  选项：付款方式 | 应付账款 | 现金付款 | 预付款
```
其余字段（真实中文标签 + name）：
| 标签 | 定位 | 类型 |
|------|------|------|
| 采购单号 | `input[name="purchaseOrderNumber"]` | 自动生成 |
| 采购单日期 | `input[name="purchaseOrderDate"]` | 预填当天 |
| 供应商联系方式 | `input[name="supplierContacts"]` | 随供应商联动 |
| 供应商手机 | `input[name="supplierPhone"]` | 随供应商联动 |
| 物流费用 | `input[name="logisticsCosts"]` | 数字 |
| 物流单号 | `input[name="logisticsSn"]` | 文本 |
| 备注 | `textarea[name="purchaseOrderNote"]` | 文本 |
| 保存采购订单 | `button:has-text("保存采购订单")` ×2（顶部+底部） | 严格模式需 `.first` |

### ★ 商品明细：选择商品弹窗（2026-10-01 实测打通）

入口按钮（页面主表单区，绿色小按钮）：
```python
page.locator('button:has-text("点击添加商品")').first().click()   # 另有「扫码枪添加商品」，别选错
```
弹窗容器：`#modalDefault`（class `modal fade in`，标题「选择商品」）
弹窗内元素：
```python
page.locator('#modalDefault select[name="searchGoodsCategoryId"]')     # 按分类筛选
page.locator('#modalDefault input[name="searchGoodsName"]').fill("贴片电阻")  # 按编号/名称搜
page.locator('#modalDefault button:has-text("搜索")').click()
# 勾选：行内 checkbox name="select_id[]"（第 1 个是全选 .select-all-checkbox）
page.locator('#modalDefault input[name="select_id[]"]').first.check()
# 两种添加方式二选一：
page.locator('#modalDefault button:has-text("点击添加")').first().click()   # 行内按钮（按行添加）
page.locator('#modalDefault button:has-text("选择商品添加")').first().click()  # 批量添加已勾选
page.locator('#modalDefault button:has-text("关闭")').first().click()
```
选中后明细行字段（N 为商品 id，如 1/2/3/4）：
```python
page.locator('input[name="goodsId[]"]')        # hidden，商品 id
page.locator('#goods_price_1')                 # = input[name="goodsPrice[]"]   单价
page.locator('#goods_buy_num_1')               # = input[name="goodsBuyNum[]"]  数量，默认 1
page.locator('#goods_tax_1')                   # = input[name="goodsTax[]"]     税率，默认 0
page.locator('#goods_amount_1')                # = input[name="goodsAmount[]"]  金额，默认 0（JS 计算）
```
⚠ 明细行 id 随商品 id 变化（goods_price_{goodsId}），稳定写法用 `input[name="goodsPrice[]"]` + `.nth(i)`。
⚠ 弹窗内 checkbox 是 iCheck 风格（`.minimal`），原始 input 被 CSS 覆盖；Playwright `.check()` 实测可用。

⚠ Playwright 定位注意：
- 页面有多个同名按钮（顶部操作条+表单底部）→ 动作前加 `.first`
- `get_by_text("选择供应商")` 会命中 select 占位 option 等多处 → 同上加 `.first`
- 商品明细「点击添加商品」弹窗已可用（商品数据已补齐）

## 已知边界

1. ~~商品数据为空~~ ✅ 已于 2026-10-01 补齐（4 个商品 + 2 分类 + 2 品牌 + 4 单位），采购订单明细可选货
2. 地区下拉 `show_address_area` 选项是省级，选完才有市级联动（自动化只选省级即可通过）
3. 所有列表页数据多时分页，断言别假设新数据在第一页（当前数据量小无此问题）
4. `input[name="goodsStock"]` readonly → 库存只能通过「其他入库 `/stock`」产生，别在商品表单里填
5. 商品表单下拉（分类/品牌/单位）在对应基础数据为空时只有占位项 → 建商品前必须先建这三类

## 一键复核脚本（frontend/scripts/）

| 脚本 | 用途 |
|------|------|
| `v5163c-probe-goods.mjs` | 探测分类/品牌/单位/商品表单字段与选项（只读） |
| `v5163c-dump-menu.mjs` | 枚举侧栏全部路由 |
| `v5163d-add-goods.mjs` | 幂等补齐商品基础数据（列表已含同名则跳过） |
| `v5163e-probe-goods-modal.mjs` | 探测采购订单「选择商品」弹窗 + 明细行字段 |

运行：
```bash
cd ai-testflow/frontend && NODE_PATH="$HOME/.workbuddy/binaries/node/workspace/node_modules" \
  env -u HTTP_PROXY -u HTTPS_PROXY -u http_proxy -u https_proxy node scripts/xxx.mjs
```
