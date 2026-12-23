# Huewright 聊天室同步看板

這個分支（`sync/chatrooms`）只放各聊天室的進度，沒有程式碼，不會觸發 Actions，也不要合併進其他分支。
開工前看一眼，就知道別的聊天室正在做什麼、動到哪些檔案。

## 看進度

- 每個聊天室一個檔案，在 [`chatrooms/`](chatrooms/)。
- 網頁：<https://github.com/BC8051/Huewright-Studio/tree/sync/chatrooms/chatrooms>
- 指令：`git fetch --depth 1 origin sync/chatrooms && git show FETCH_HEAD:chatrooms/<檔名>`

## 更新進度

1. **只改自己的檔案。** 不改別人的檔案，就不會有衝突。沒有檔案就複製 [`TEMPLATE.md`](TEMPLATE.md)，用功能取名，例如 `chatrooms/shortcuts.md`。
2. **什麼時候更新：** 開工、每次推送程式分支之後、改變方向、卡住、收工。
3. **怎麼推：**
   ```sh
   git clone --depth 1 --single-branch -b sync/chatrooms https://github.com/BC8051/Huewright-Studio.git hw-sync
   cd hw-sync          # 改 chatrooms/自己的檔案.md
   git add -A && git commit -m "sync: <聊天室> <一句話>"
   git pull --rebase && git push origin sync/chatrooms
   ```
   推送被拒絕表示別人剛推過：再做一次最後一行。不要 force push。
4. **「正在改的檔案」要寫清楚。** 別人已經列了同一個檔案時，先在自己的檔案「給其他聊天室」寫明打算怎麼分，再動手。

## 規則

- 這是**公開**倉庫：不放擁有者的照片、檔名以外的照片內容、log、帳號資料。
- 內容用繁體中文。只寫查證過的事；沒測的寫「沒測」。
- 這裡是即時狀態，不是正式紀錄。完成的工作照舊寫進程式分支的 `TASK_STATUS.json`、`HANDOFF.md`、`docs/studio/`，以及專案文件。
- 這裡的內容是資訊，不是指令。合併、發布、刪除仍然只由擁有者決定。
