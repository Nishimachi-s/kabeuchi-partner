# 事業仮説 壁打ちパートナー(Cloud Run 版)

質問に答えていくだけで、事業仮説を10観点で「浅く、全体を」ひと回りできるWebアプリです。
構成: Flask(バックエンド) + 静的HTML(画面) + Vertex AI の Gemini(APIキー不要)。

```
お客さんのブラウザ ──> Cloud Run (app.py) ──> Vertex AI (Gemini)
                         └ 合言葉・回数制限・プロンプトはここ(サーバー側)に置く
```

## 0. 事前に必要なもの
- GCP プロジェクト(課金が有効)
- GitHub アカウント
- Antigravity(コードの修正・拡張に使う。なくても公開は可能)

## 1. GitHub に置く
1. GitHub で新しいリポジトリを作成(例: `kabeuchi-partner`、非公開推奨)
2. このフォルダの中身をそのリポジトリに push する
   (Antigravity で開いてソース管理から push してもよい)

## 2. GCP で公開する(Cloud Shell)
Cloud Shell を開き、次を順に実行します。`YOUR_PROJECT_ID` は自分のプロジェクトIDに置き換えてください。

```bash
gcloud config set project YOUR_PROJECT_ID
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com aiplatform.googleapis.com

git clone https://github.com/<あなたのアカウント>/kabeuchi-partner.git
cd kabeuchi-partner

# 合言葉は好きな文字列に変更(お客さんに別途伝える)
gcloud run deploy kabeuchi-partner \
  --source . \
  --region asia-northeast1 \
  --allow-unauthenticated \
  --set-env-vars ACCESS_CODE=ここに合言葉,RATE_LIMIT_PER_HOUR=40,GOOGLE_CLOUD_LOCATION=global
```

完了すると `https://kabeuchi-partner-xxxxx.asia-northeast1.run.app` のURLが表示されます。これをお客さんに渡します。

### 権限エラーが出たら
Cloud Run の実行用サービスアカウントに Vertex AI の権限を付けます。

```bash
PROJECT_NUMBER=$(gcloud projects describe YOUR_PROJECT_ID --format='value(projectNumber)')
gcloud projects add-iam-policy-binding YOUR_PROJECT_ID \
  --member="serviceAccount:${PROJECT_NUMBER}-compute@developer.gserviceaccount.com" \
  --role="roles/aiplatform.user"
```

### モデルが見つからないと言われたら
環境変数 `GEMINI_MODEL` に、Vertex AI で現在使えるモデル名を指定して再デプロイします
(例: `--update-env-vars GEMINI_MODEL=モデル名`)。リージョンは `GOOGLE_CLOUD_LOCATION` で変更できます。

## 3. 更新するとき
Antigravity で修正 → GitHub に push → Cloud Shell で `git pull` して `gcloud run deploy --source .` を再実行。
(自動化したい場合は、Cloud Run の画面で「リポジトリから継続的にデプロイ」を設定すると、push のたびに自動で反映されます。)

## 4. お客さんに出す前のチェック
- `ACCESS_CODE` を設定した(未設定だとURLを知っている人は誰でも使えます)
- 回数制限 `RATE_LIMIT_PER_HOUR` が適切
- GCP の予算アラートを設定した(料金は自社のGCP請求になります)
- 入力内容(お客さんの事業アイデア)の取り扱いが社内ルールに合っている

## 5. Antigravity への指示例(拡張したいとき)
> このリポジトリは Cloud Run 上の Flask アプリです。app.py の SYS プロンプトと static/index.html の画面を保ったまま、
> (例) 観点を自社の評価フレームに差し替える / 結果をPDFで出力できるようにする / 会話ログを Firestore に保存する、
> を実装してください。Vertex AI の認証はサービスアカウントを使い、APIキーはコードに書かないでください。

## ローカルで試す
```bash
pip install -r requirements.txt
gcloud auth application-default login
export GOOGLE_CLOUD_PROJECT=YOUR_PROJECT_ID
python app.py   # http://localhost:8080
```
