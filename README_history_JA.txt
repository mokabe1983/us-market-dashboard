米国市場履歴機能 History V1 開発用パッケージ
対象: mokabe1983/us-market-dashboard
本番への反映は開発テスト合格後のみ行うこと。

1. main (d45d414...) から dev-history-v1 ブランチを作成。
2. ZIP展開後、archive.py、history.html、test_archive.py、test_browser.py、
   .github/workflows/update.yml の5ファイルを開発ブランチに登録。
   generate.py と requirements.txt は変更しない。
   .github/workflows/update.yml は既存の同名ファイルを置換。
3. pushで Update market dashboard の開発ブランチ用テストが起動。
   起動しなければ Actions > Update market dashboard > Run workflow で
   dev-history-v1 を指定（mainは選ばない）。
4. unit tests、browser tests、実HTML生成、圧縮・整合性の確認が成功すること。
   history-v1-preview の成果物を確認。開発ブランチからPagesへは公開しない。
5. 全テストに合格してから、mainへの反映を検討。
   mainへの対象ファイルのpushで本番公開が起動する。
   archive-data は本番初回に生成される。専用ブランチの現行3年分を
   親なしコミットで維持し、force-with-lease でのみ書き換える。
   mainを強制更新しない。既存の最新ページ生成は変更しない。
   アーカイブ処理エラーは最新ページの公開処理を止めない。
   ただしアーカイブが失敗するとその公開回の履歴リンクがなくなる場合がある。
   GitHub側の未到達オブジェクトの物理削除時期は保証されない。
   最初の保存は実際の現在公開ページと新規生成ページ。過去の遡及再生成なし。
   3年の期限はNY日付基準・更新時点で適用。
   HTML描画ライブラリは元ページのバージョン指定CDNを利用する。
   本番前にMac/iPad/Safariの表示確認を推奨。
   
ローカルで実施済み: Python単体テスト3件成功、ローカルGitへの保存/更新テスト合格。
未実施: GitHub Actions本番権限、ブラウザテスト（ローカルChromium実行環境が不足）、
実データの圧縮保存、公開サイトの閲覧確認。
