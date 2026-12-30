"""The words of the page for the client (client_proof.py), in its three languages. Not in ui_strings.json: the page has the language that was chosen for the
client, whatever the program speaks, and no text of the program may be translated by them."""

WORDS = {
    'zh-Hant': {'ask': '勾選喜歡的照片，再按「複製編號」，把複製的文字傳回來。', 'chosen': '已選 {n} / {all}', 'only': '只看已選的', 'every': '看全部',
                'copy': '複製編號', 'copied': '已複製。貼到訊息裡傳回來就可以了。', 'by_hand': '這裡不能自動複製，請選取上面的文字再複製。',
                'none': '還沒有選照片。', 'clear': '全部取消', 'sure': '取消所有勾選？', 'take': '選這張', 'close': '關閉', 'before': '上一張', 'after': '下一張',
                'text': '傳回的文字', 'keep': '關掉這個頁面再打開，勾選會留著。', 'lose': '這個瀏覽器不會記住勾選，關掉頁面前請先複製。',
                'plain': '這裡不能勾選。請記下喜歡的照片編號，寫在訊息裡傳回來。', 'photo': '照片 {n}'},
    'zh-Hans': {'ask': '勾选喜欢的照片，再按“复制编号”，把复制的文字传回来。', 'chosen': '已选 {n} / {all}', 'only': '只看已选的', 'every': '看全部',
                'copy': '复制编号', 'copied': '已复制。粘贴到消息里传回来就可以了。', 'by_hand': '这里不能自动复制，请选中上面的文字再复制。',
                'none': '还没有选照片。', 'clear': '全部取消', 'sure': '取消所有勾选？', 'take': '选这张', 'close': '关闭', 'before': '上一张', 'after': '下一张',
                'text': '传回的文字', 'keep': '关掉这个页面再打开，勾选会留着。', 'lose': '这个浏览器不会记住勾选，关掉页面前请先复制。',
                'plain': '这里不能勾选。请记下喜欢的照片编号，写在消息里传回来。', 'photo': '照片 {n}'},
    'en': {'ask': 'Tick the photos you like, press Copy Numbers and send the copied text back.', 'chosen': '{n} of {all} chosen', 'only': 'Chosen Only',
           'every': 'Show All', 'copy': 'Copy Numbers', 'copied': 'Copied. Paste it into a message and send it back.',
           'by_hand': 'It could not be copied here. Select the text above and copy it.', 'none': 'No photo is chosen yet.', 'clear': 'Clear',
           'sure': 'Clear all ticks?', 'take': 'Choose', 'close': 'Close', 'before': 'Previous', 'after': 'Next', 'text': 'Text to send back',
           'keep': 'Your ticks stay when you close this page and open it again.', 'lose': 'This browser does not remember your ticks. Copy them before you close the page.',
           'plain': 'Ticking does not work here. Note the numbers of the photos you like and write them in a message.', 'photo': 'Photo {n}'}}
