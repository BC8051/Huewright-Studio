# F7 · 模型與授權清單

F7 沒有新增任何權重，全部來自 `MODEL_REGISTRY.json`，並依登錄的 SHA-256 安裝。權重不進 Git。

| 用途 | 模型（版本） | 授權 | F7 用法 |
|---|---|---|---|
| 深度 | Depth Anything V2 Small FP32（`fp32-c3b67641`） | Apache-2.0 | 基準；兩階段、flip 實驗 |
| 深度 | Depth Anything V2 Small Q4（`q4-c3b67641`） | Apache-2.0 | 比較 |
| 主體 | U²-Net-P（`u2netp-309c8469`） | Apache-2.0 | 主體機率、對焦 |
| Matte | BiRefNet Lite（`birefnet-lite-dc064531`） | MIT（程式），權重依登錄 | F6 hybrid 的 alpha |
| Matte | MODNet（`modnet-fp32-fa2fa546`） | Apache-2.0 | 安裝（arena 依賴），F7 未作為主要輸入 |
| 修補 | LaMa FP32（`lama-fp32-c3c0c9e4`） | 依登錄 | 由 stage_models 一併安裝，F7 未使用 |

排除的模型（沿用 `../MODEL_LICENSES.md`，F7 沒有下載）：

- DA V2 Base／Large：CC BY-NC 4.0。
- Depth Pro／Depth Pro 2：Apple AMLR。
- MoGe／MoGe-2：權重 CC BY-NC-SA 4.0。
- DA3 Small／Base：模型卡標 Apache-2.0，但轉換忠實度、資料來源與再散布權利尚未查證；F4 已測過，結果好壞參半。

第三方程式：F7 沒有引入任何第三方程式碼。WGSL 的補償累加依 Ogita、Rump、Oishi（2005）的公開演算法獨立撰寫；wgpu 是既有的鎖定依賴。
