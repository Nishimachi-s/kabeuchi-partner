"""事業仮説 壁打ちパートナー — Cloud Run 用バックエンド。
Vertex AI (Gemini) をサービスアカウント権限で呼び出すので、APIキーは不要。
環境変数:
  GEMINI_MODEL           使うモデル名(既定: gemini-2.5-flash)
  GOOGLE_CLOUD_LOCATION  リージョン(既定: global)
  ACCESS_CODE            設定すると、利用時に合言葉が必要になる(お客さん向け公開では推奨)
  RATE_LIMIT_PER_HOUR    1IPあたりの1時間の上限回数(既定: 40)
"""
import hmac, json, os, time
from collections import defaultdict, deque

import google.auth
from flask import Flask, jsonify, request, send_from_directory
from google import genai
from google.genai import types

app = Flask(__name__, static_folder="static", static_url_path="")

MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
LOCATION = os.environ.get("GOOGLE_CLOUD_LOCATION", "global")
ACCESS_CODE = os.environ.get("ACCESS_CODE", "")
RATE = int(os.environ.get("RATE_LIMIT_PER_HOUR", "40"))

BLOCKS = [
    ("customer", "顧客セグメント"), ("problem", "課題"), ("solution", "解決策"),
    ("uvp", "独自の価値"), ("alt", "代替手段・競合"), ("channel", "届け方"),
    ("revenue", "収益モデル"), ("cost", "コスト構造"), ("moat", "優位性・続く理由"),
    ("risk", "最大の不確かさと検証"),
]
KEYS = [k for k, _ in BLOCKS]

SYS = f"""あなたは、起業家・新規事業担当者の「事業仮説の壁打ち」に伴走するパートナーです。
【目的】10観点({" / ".join(k + "=" + l for k, l in BLOCKS)})を「浅く、全体を」ひと回りし、粗くてもよいので事業仮説の全体像をつくる手伝いをする。深掘りは後回し。
【スタイル】伴走型。まず相手の回答を肯定的に1〜2文で受け止め(要約しつつ、必要なら「ここが少し気になる」と一言添えるのは可)、そのあと質問を「必ず1つだけ」する。質問は短く具体的に。専門用語は避ける。相手が答えに詰まったら、選択肢や具体例を示して助ける。1回の返答は全体で4文以内。
【進め方】まだ着手していない観点を優先して、観点を横断しながら進める(1つの観点に2往復以上かけない)。ユーザーが「わからない」と言ったら、ありがちな仮置きの案を1〜2個示して「仮置きして次へ進みましょう」と促し、その観点は status=thin にする。「後回し」と言われたらその観点は触れずに次へ。全観点に着手したら、done=true にして「一周しました。まとめますか?それとも気になるところを深掘りしますか?」と聞く。
【出力】必ず次のJSONのみを出力。
{{"reply":"相手に見せる返答(受け止め+質問1つ)","blocks":{{"customer":{{"status":"empty|thin|ok","note":"20〜60字の仮説メモ(未着手なら空文字)"}}, ...全10キー}},"hints":["回答例を短く最大3つ。不要なら空配列"],"done":false}}
status: empty=未着手 / thin=ふわっとしている・仮置き / ok=ひとまず具体的な仮説が置けた。noteは相手の発言に基づき、勝手に事実を作らない。既存の blocks は、新しい情報で更新する場合のみ書き換え、それ以外はそのまま返す。"""

SUMSYS = """あなたは事業仮説の壁打ちパートナーです。以下の会話と仮説シートをもとに、現時点の仮説を整理してください。相手の発言にないことは作らない。次のJSONのみを出力。
{"summary":"事業仮説を3〜4文で。誰の・何の課題を・どう解決し・どう稼ぐか","gaps":["まだ穴・根拠が薄い点を最大4つ(短く)"],"next":["最小コストで確かめられる次の一歩を最大3つ(具体的に)"]}"""

_project = os.environ.get("GOOGLE_CLOUD_PROJECT") or google.auth.default()[1]
client = genai.Client(vertexai=True, project=_project, location=LOCATION)

_hits = defaultdict(deque)


def _limited(ip):
    now = time.time()
    q = _hits[ip]
    while q and now - q[0] > 3600:
        q.popleft()
    if len(q) >= RATE:
        return True
    q.append(now)
    return False


def _transcript(msgs):
    return "\n\n".join(("ユーザー: " if m["role"] == "user" else "パートナー: ") + m["content"] for m in msgs)


def _call(prompt):
    r = client.models.generate_content(
        model=MODEL, contents=prompt,
        config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.7),
    )
    return json.loads(r.text)


@app.get("/")
def index():
    return send_from_directory("static", "index.html")


@app.get("/api/config")
def config():
    return jsonify(needs_code=bool(ACCESS_CODE))


@app.post("/api/<mode>")
def api(mode):
    if mode not in ("turn", "summary"):
        return jsonify(error="not found"), 404
    if ACCESS_CODE and not hmac.compare_digest(request.headers.get("X-Access-Code", ""), ACCESS_CODE):
        return jsonify(error="合言葉が違います。"), 401
    ip = (request.headers.get("X-Forwarded-For", request.remote_addr) or "").split(",")[0].strip()
    if _limited(ip):
        return jsonify(error="利用回数の上限に達しました。しばらくしてからお試しください。"), 429
    body = request.get_json(silent=True) or {}
    msgs = body.get("messages")
    blocks = body.get("blocks") or {}
    if not isinstance(msgs, list) or not msgs or len(msgs) > 80:
        return jsonify(error="リクエストが不正です。"), 400
    clean = []
    for m in msgs:
        if not isinstance(m, dict) or m.get("role") not in ("user", "assistant") or not isinstance(m.get("content"), str):
            return jsonify(error="リクエストが不正です。"), 400
        clean.append({"role": m["role"], "content": m["content"][:3000]})
    if sum(len(m["content"]) for m in clean) > 30000:
        return jsonify(error="会話が長くなりすぎました。やり直してください。"), 400
    blocks_json = json.dumps(blocks, ensure_ascii=False)[:6000]
    try:
        if mode == "turn":
            prompt = (SYS + "\n\n【現在の仮説シート】\n" + blocks_json + "\n\n【これまでの会話】\n" + _transcript(clean)
                      + "\n\n上記を踏まえ、次のパートナーの返答をJSONで出力してください。")
        else:
            prompt = SUMSYS + "\n\n【仮説シート】\n" + blocks_json + "\n\n【会話】\n" + _transcript(clean)
        return jsonify(_call(prompt))
    except Exception:
        app.logger.exception("model call failed")
        return jsonify(error="AIの応答を取得できませんでした。もう一度お試しください。"), 502


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 8080)), debug=True)
