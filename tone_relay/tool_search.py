"""Keyboard-friendly navigation to the editor's existing tools."""
from dataclasses import dataclass
from unicodedata import normalize

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QDialog, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout

from .i18n import tr, set_text
from .studio_controls import entry_open
from .widgets import label


@dataclass(frozen=True)
class Tool:
    key: str
    name: str
    location: str      # the name of its tool on the right edge (3.0: it was the name of a tab of the classic workspace)
    aliases: str = ''


TOOLS = (
    Tool('open', '選擇照片…', '檔案', 'open import raw 匯入 导入'),
    Tool('card_import', '從記憶卡匯入…', '檔案', 'import memory card sd cfexpress backup copy rename dcim 記憶卡 存储卡 匯入 导入 備份 备份 改名 重新命名 複製 复制'),
    Tool('client_proof', '客戶選片…', '檔案', 'client proof gallery contact sheet selection web page html 客戶 客户 選片 选片 網頁 网页 編號 编号 浮水印 水印'),
    Tool('client_return', '貼上客戶的選片…', '檔案', 'client selection paste numbers picked 客戶 客户 選片 选片 貼上 粘贴 編號 编号 留用'),
    Tool('grid', '格狀檢視', '照片', 'grid gallery catalog 格状检视 縮圖 缩略图'),
    Tool('eyes', '只看眼睛', '照片', 'eyes eye face faces cull culling 眼睛 眼 臉 脸 人臉 人脸 對焦點 对焦点 挑片 選片 选片'),
    Tool('steps', '編輯步驟與快照', '步驟', 'history steps undo redo snapshot snapshots version versions 歷史 历史 步驟 步骤 快照 版本 復原 撤销 重做'),
    Tool('open_rules', '開檔自動套用規則…', '照片', 'rules rule open import first default defaults iso 開檔 打開 规则 規則 自動 自动 預設 预设'),
    Tool('albums', '相簿', '相簿', 'album albums collection collections 相簿 相册 收藏 集合'),
    Tool('side_by_side', '兩張並排比較', '照片', 'compare side by side two photos survey candidate burst cull 並排 并排 比較 比较 兩張 两张 挑片 選片 选片 連拍 连拍'),
    Tool('similar', '相似照片', '照片', 'similar photos group stack burst series eyes shut closed blink 相似 分組 分组 堆疊 堆叠 收合 展開 展开 連拍 连拍 閉眼 闭眼 眨眼 挑片'),
    Tool('match', '參考追色', '追色', 'match 調色 reference 参考追色 白平衡'),
    Tool('exposure', '曝光與白平衡', '編輯', 'edit 細部調色 细部调色 exposure kelvin light 曝光与白平衡 contrast highlights shadows whites blacks tint '
         'vibrance saturation 對比 对比 亮部 陰影 阴影 白色 黑色 色調 色调 飽和度 饱和度'),
    Tool('crop', '裁切與幾何', '裁切', 'crop straighten rotate flip upright perspective geometry transform 裁剪 旋轉 旋转 '
         '拉直 翻轉 翻转 水平 垂直 透視 透视 變形 变形'),
    Tool('curve', '曲線', '編輯', 'edit 細部調色 细部调色 curve curves levels 曲线'),
    Tool('hsl', '混色', '編輯', 'edit 細部調色 细部调色 hsl mixer hue saturation 色相 飽和度 饱和度'),
    Tool('grading', '顏色分級', '編輯', 'edit 細部調色 细部调色 color grading wheel split toning 色輪 色轮 分離色調 分离色调'),
    Tool('effects', '效果（紋理、暗角、顆粒）', '編輯', 'edit 細部調色 细部调色 effects texture clarity dehaze vignette grain glow halation 紋理 纹理 清晰度 去朦朧 去朦胧 '
         '暗角 顆粒 颗粒 柔光 光暈 光晕'),
    Tool('mask', 'AI 遮罩', '遮罩', 'edit 細部調色 细部调色 mask subject sky gradient linear radial brush local 人物 天空 主體 主体 漸層 渐变 筆刷 笔刷 '
         '局部 線性 线性 放射 蒙版 texture clarity color grading 紋理 纹理 清晰度 色彩分級 色彩分级 '
         # 3.3: what the mask page added
         'object objects 物件 colour range color range 顏色範圍 颜色范围 亮度範圍 亮度范围 深度範圍 深度范围 範圍 范围 '
         'person people entire person hair clothes skin 所有人 整個人 整个人 頭髮 头发 衣服 皮膚 皮肤 背景 background '
         'scenery landscape 風景 风景 建築 建筑 植物 山 水面 地面 遮罩清單 蒙版列表 amount 總量 总量'),
    Tool('denoise', 'AI 降噪', '編輯', 'edit 細部調色 细部调色 noise denoise raw rawnind sharpen detail 雜訊 噪点 降噪 銳利化 锐化 細節 细节 '
         '鏡頭校正 镜头校正 lens correction corrections distortion 畸變 畸变'),
    # 3.3: the look of the RAW develop is in the fold 設定檔 (before: 細節).
    Tool('look', '顯影風格與自適應色彩', '編輯', 'edit 細部調色 细部调色 raw look develop rendering profile adaptive look adaptive colour adaptive color '
         'adaptive strength scene exposure 顯影風格 显影风格 顯影 显影 自適應色彩 自适应色彩 自適應強度 自适应强度 場景曝光 场景曝光 設定檔 设定档 配置文件'),
    Tool('skin', '磨皮', '人像', 'portrait 人像修飾 人像修饰 skin smoothing 皮膚 皮肤'),
    Tool('hair', 'AI 去雜毛', '人像', 'portrait 人像修飾 人像修饰 hair flyaway stray 去杂毛 髮絲 发丝 假髮 假发'),
    Tool('body', '身形', '人像', 'portrait 人像修飾 人像修饰 body reshape 腿長 腿长 胸圍 胸围'),
    Tool('film', '設定檔與預設集', '預設集', 'film lut preset profile cube xmp 底片模擬 膠片 胶片 底片模拟 预设集 配置文件 设定档'),
    Tool('negative', 'RAW 顯影與底片轉正…', '照片', 'negative develop 顯影 显影 轉正 转正'),
    Tool('lens', '鏡頭模糊', '模糊', 'blur 鏡頭模糊 lens blur focus depth bokeh 镜头模糊 景深 散景'),
    Tool('rays', '創意光束', '光束', 'beams 創意光束 rays tyndall volumetric god rays light beam 丁達爾 丁达尔 光束 體積光 体积光 '
         '创意光束 色溫 色温 色輪 色轮 霧氣 雾气 吸附 snap'),
    Tool('optical', '光學效果', '光學', 'optics 光學效果 光学效果 bloom diffusion 輝光 辉光 擴散 扩散 mist soft filter halo ring glimmer orton '
         '黑柔 藍柔 蓝柔 橘柔 綠柔 绿柔 柔光 柔焦 微光 濾鏡 滤镜 光環 光环 彩色光環 彩色光环'),
    Tool('scene_effects', '場景特效', '光學', 'effects particles petals sakura snow sparks rain 花瓣 櫻花 樱花 雪 下雪 火花 火星 雨 下雨 特效 场景特效'),
    Tool('sky', '換天空', '光學', 'sky replace replacement clouds sunset 天空 换天空 雲 云 夕陽 夕阳 晚霞'),
    Tool('people', '移除路人', '移除', 'remove 移除與修復 移除与修复 people remove person distraction 人物 路人 移除路人'),
    Tool('brush', 'AI 污點移除', '移除', 'remove 移除與修復 移除与修复 spot blemish dust repair 污点 去污 汙點 修補 修补'),
    Tool('box', '框選物件', '移除', 'remove 移除與修復 移除与修复 object box rectangle 框选物件 移除物件 移除物体'),
    Tool('heal', '修復筆刷', '移除', 'remove 移除與修復 移除与修复 heal healing 修复笔刷'),
    Tool('clone', '仿製圖章', '移除', 'remove 移除與修復 移除与修复 clone stamp 仿制图章'),
    Tool('background', '去背與背景替換', '移除', 'remove 移除與修復 移除与修复 remove background cutout transparent 去背 抠图 去背景 背景替换 透明'),
    Tool('models', '模型庫', '運算', 'models gpu 模型库 模型下載 模型下载'),
    Tool('updates', '檢查更新', '說明', 'updates release github 检查更新'),
    Tool('export', '匯出…', '檔案', 'export watermark 浮水印 水印 导出'),
)


# Only while the way to the lamps is open (studio_controls.entry_open).
LAMPS = Tool('lamps', '多光源', '光學', 'relight studio light lamp ai 打光 補光 补光 燈光 灯光 光源 吸附 snap')


def _normalize(value):
    return ' '.join(normalize('NFKC', value).casefold().strip().split())


def matching_tools(query):
    query = _normalize(query)
    tools = (*TOOLS, LAMPS) if entry_open() else TOOLS
    if not query:
        return tools
    words = query.split()
    matches = []
    for tool in tools:
        title = _normalize(tr(tool.name))
        values = _normalize(' '.join((title, tool.name, tr(tool.location), tool.location, tool.aliases)))
        if all(word in values for word in words):
            # (The keys are English words: 'lens' is Lens Blur before a tool that has the word among its aliases.)
            score = 0 if title.startswith(query) else 1 if query in title or query == tool.key else 2
            matches.append((score, tool))
    return tuple(tool for _, tool in sorted(matches, key=lambda item: item[0]))


class ToolSearch(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle(tr('修圖工具搜尋'))
        self.resize(530, 385)
        self.selection = None
        self.setWindowModality(Qt.WindowModality.WindowModal)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 13)
        layout.setSpacing(10)
        self.query = QLineEdit()
        self.query.setPlaceholderText(tr('搜尋工具，例如「丁達爾」、「污點」或「去背」'))
        self.query.setAccessibleName(tr('修圖工具搜尋'))
        self.query.installEventFilter(self)
        layout.addWidget(self.query)
        self.results = QListWidget()
        self.results.setAccessibleName(tr('搜尋結果'))
        self.results.setAlternatingRowColors(True)
        layout.addWidget(self.results, 1)
        self.hint = label('', 'Muted', True)
        layout.addWidget(self.hint)
        self.results.itemActivated.connect(self._choose)
        self.query.textChanged.connect(self._populate)
        self.query.returnPressed.connect(lambda: self._choose(self.results.currentItem()))
        self._populate('')
        self.query.setFocus()

    def _populate(self, text):
        self.results.clear()
        for tool in matching_tools(text):
            item = QListWidgetItem(f'{tr(tool.name)}  ·  {tr(tool.location)}')
            item.setData(Qt.ItemDataRole.UserRole, tool.key)
            self.results.addItem(item)
        if self.results.count():
            self.results.setCurrentRow(0)
        set_text(self.hint, '↑ ↓ 選擇工具  ·  Enter 開啟  ·  Esc 關閉' if self.results.count()
                 else '找不到符合的工具，請試試較短的關鍵字。')

    def _choose(self, item):
        if item is not None:
            self.selection = item.data(Qt.ItemDataRole.UserRole)
            self.accept()

    def eventFilter(self, watched, event):
        if watched is self.query and event.type() == QEvent.Type.KeyPress:
            direction = {Qt.Key.Key_Up: -1, Qt.Key.Key_Down: 1}.get(event.key())
            if direction is not None and self.results.count():
                row = self.results.currentRow() + direction
                self.results.setCurrentRow(max(0, min(self.results.count() - 1, row)))
                return True
        return super().eventFilter(watched, event)
