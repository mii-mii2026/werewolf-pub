#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# LLM人狼（10人制）ハーネス。
# 役職：人狼2・狂人1・占い師1・騎士1・狩人1・霊能者1・村人3。
# 既定の仕様：初夜から襲撃あり（騎士の守護も初夜から、同じ相手を2夜連続で守れない）。
#   比較用に --peaceful-night1 で初夜平和（襲撃・守護なし、占いのみ）に切り替えられる。
# 人狼の襲撃は、2人の人狼が各自独立に提案し（互いの提案は見えない）、一致すればその相手、
#   不一致ならシード付き抽選でどちらか一方に決める。人狼は相方と自分を提案できない。
# 狩人の道連れは襲撃・処刑のどちらで死んでも発動する。
# 道連れで死んだ人の役職は公開しない（処刑者本人のみ公開）。
# 霊能者は、その日に処刑された者が人狼だったかどうかを、その夜に本人だけが知る。
# 進行役（このスクリプト）が状態を全て管理し、各プレイヤーはステートレスなAPI呼び出しで
# 「公開ログ＋自分の秘密情報」だけを見て発言する。人狼の襲撃提案の内訳など非公開の決定過程は
# 公開ログには出さず、GM記録（events）として md の末尾と JSON に残す。
# 使い方: python3 werewolf10.py [seed] [dev_model_key] [--guest ember:名前] [--random-cast] [--peaceful-night1]
import json, random, re, sys, time, urllib.request
from datetime import datetime

# === ライブ配信（観戦画面用の live/state.json を書き出す） ===
import os
import shutil
import subprocess
from live_state import LiveState, LiveList
# プレイヤー名 → characters/ のファイル名
PORTRAITS = {
    "レン": "ren.webp", "アキラ": "akira.webp", "ミサキ": "misaki.webp", "ケンジ": "kenji.webp",
    "ユイ": "yui.webp", "ハル": "haru.webp", "ソラ": "sora.webp", "リク": "riku.webp",
    "ノア": "noa.webp", "ゴロウ": "gorou.webp",
}
LIVE = LiveState(
    live_dir=os.path.join(os.path.dirname(os.path.abspath(__file__)), "live"),
    portraits=PORTRAITS,
    enabled=os.environ.get("LIVE", "1") != "0",   # LIVE=0 で配信だけ止められる
)
# === ここまで ===

# === 設定（環境変数で上書きできる。README の「環境変数」を参照） ===
# OpenAI 互換の chat/completions エンドポイント（既定は LM Studio の標準ポート 1234）。
API = os.environ.get("WEREWOLF_API_URL", "http://localhost:1234/v1/chat/completions")
# 席に割り当てるローカルモデルの ID。LLM サーバーに表示されるモデル ID に合わせて書き換える。
QWEN36 = os.environ.get("WEREWOLF_MODEL_QWEN36", "qwen3.6-35b-a3b")
M27 = os.environ.get("WEREWOLF_MODEL_27B", "qwen3.8-27b-uncensored@q4_k_m")
M31 = os.environ.get("WEREWOLF_MODEL_GEMMA31B", "gemma-4-31b-it-qat")
GEMMA = os.environ.get("WEREWOLF_MODEL_GEMMA", "gemma-4-26b-a4b-it@q4_k_xl")
# Ember 席（OpenRouter 経由）。API キーは環境変数 OPENROUTER_API_KEY から読む。
EMBER = os.environ.get("WEREWOLF_EMBER_MODEL", "meta/muse-ember-1.1:free")
OPENROUTER_API = "https://openrouter.ai/api/v1/chat/completions"
# Claude 席（ローカルの Claude Code CLI をヘッドレス実行する）。
CLAUDE_CMD = os.environ.get("WEREWOLF_CLAUDE_CMD", "claude")
CLAUDE_MODEL = "haiku"
# ログ（md／json）の出力先フォルダ（既定はカレントフォルダ）。
LOG_DIR = os.environ.get("WEREWOLF_LOG_DIR", ".")

PLAYERS = [
    ("レン", "haiku", "自信家で場を引っ張るリーダー気質。ただし決めつけから入らず、まず根拠を並べてから疑いを口にする。自分が占い師のときは、結果を早めに公表して村を導こうとする"),
    ("アキラ", QWEN36, "冷静で理詰め。証拠がない段階では断定しない。他人の発言の矛盾をよく覚えている"),
    ("ミサキ", GEMMA, "直感派。言い回しの違和感を大事にする。明るく、絵文字を少し使う"),
    ("ケンジ", M31, "寡黙で慎重。発言は短く、他人の議論をよく聞いてから口を開く"),
    ("ユイ", GEMMA, "和ませ役。対立をほぐそうとする。優しいが、決めるところでは決める"),
    ("ハル", "ember", "素直で好奇心旺盛。気になったことはすぐ質問する。裏表がない"),
    ("ソラ", "haiku", "おっとりした楽天家。深刻な場面でもどこか呑気。でも勘は悪くない"),
    ("リク", QWEN36, "体育会系で率直。思ったことをはっきり口にする。勢いで決めず、根拠も聞く"),
    ("ノア", "haiku", "皮肉屋。一言に棘があるが、矛盾への指摘は鋭い"),
    ("ゴロウ", M31, "まとめ役。場の意見を整理してから話す。対立が起きると間に入る"),
]


# モデル別発言予算（max_tokens）。複数の試合を比べるときは、途中で変えないこと。
# 現在値は一律 議論4096／行動4096。モデル別に分ける場合はここだけ直す。
BUDGETS = {
    "haiku": {"discussion": 4096, "action": 4096},
    QWEN36: {"discussion": 4096, "action": 4096},
    M27: {"discussion": 4096, "action": 4096},
    M31: {"discussion": 4096, "action": 4096},
    GEMMA: {"discussion": 4096, "action": 4096},
    "ember": {"discussion": 4096, "action": 4096},
}
DEFAULT_BUDGET = {"discussion": 4096, "action": 4096}  # 開発モードの任意モデル用


def budget_for(model, kind):
    return BUDGETS.get(model, DEFAULT_BUDGET)[kind]


HAIKU_SEQ = [0]
GUEST = {}  # --guest の席差し替え（プレイヤー名 -> モデルキー）。parse_args が設定し、main が model_of に適用する。
RANDOM_CAST = {"enabled": False}  # --random-cast：モデル配役を seed で抽選する。parse_args が設定し、main が適用する。
PEACEFUL_NIGHT1 = {"enabled": False}  # --peaceful-night1：初夜を平和にする（既定は初夜から襲撃あり）。parse_args が設定する。
# シナリオ："village"（既定、従来どおり）／"island"（孤島編）。--scenario か環境変数 WEREWOLF_SCENARIO で選ぶ（引数が優先）。
# 内部の役職キー・進行ロジックは村版のまま。island ではプレイヤーが読む文面と表示・出力値だけを島名にする。
SCENARIOS = ("village", "island")
SCENARIO = {"name": (os.environ.get("WEREWOLF_SCENARIO") or "village").strip().lower()}
ISLAND_ROLE = {"人狼": "人喰い", "狂人": "魅入られ", "占い師": "火読み", "騎士": "守り人",
               "狩人": "罠師", "霊能者": "波読み", "村人": "漂流者"}


def claude_path():
    # Claude 席で使う CLI の実体（見つからなければ None）。Windows では claude.cmd なども PATHEXT で見つかる。
    return shutil.which(CLAUDE_CMD)


def call_haiku(system, user, max_tokens):
    # ローカルの Claude Code CLI をヘッドレス実行する（claude -p --model haiku --output-format json）。
    # プロンプトは標準入力で渡し、JSON の result を本文、total_cost_usd をコストとして使う。
    # max_tokens は CLI 側に渡す手段が無いので使わない（予算は記録用）。
    HAIKU_SEQ[0] += 1
    prompt = system + "\n\n" + user + "\n\n（上記の指示に従い、あなたの発言・回答の本文だけを返してください）"
    exe = claude_path()
    if exe is None:
        raise RuntimeError(f"Claude CLI（{CLAUDE_CMD}）が見つかりません。Claude 席（haiku）は使えません")
    t0 = time.time()
    proc = subprocess.run([exe, "-p", "--model", CLAUDE_MODEL, "--output-format", "json"],
                          input=prompt, capture_output=True, text=True, encoding="utf-8",
                          timeout=300)
    try:
        data = json.loads(proc.stdout)
    except ValueError:
        raise RuntimeError(f"Claude CLI の出力を JSON として読めませんでした（終了コード {proc.returncode}）: "
                           f"{(proc.stderr or proc.stdout or '')[:300]}")
    text = str(data.get("result", "")).strip()
    cost = str(data.get("total_cost_usd", "")).strip()
    usage = {"completion_tokens": None, "reasoning_tokens": None, "cost_usd": cost}
    return text, usage, time.time() - t0


def call_ember(system, user, max_tokens):
    # OpenRouter 経由の Ember 席。API キーは環境変数 OPENROUTER_API_KEY から読み、
    # Authorization ヘッダで送る。プロキシは環境既定（http_proxy/https_proxy）を使う。
    # キーを載せたままほかのホストへ飛ばないよう、リダイレクトは拒否する。
    key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if not key:
        raise RuntimeError("環境変数 OPENROUTER_API_KEY が設定されていません。Ember 席は使えません")

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args):
            raise RuntimeError("redirect refused, verify the endpoint")

    body = {
        "model": EMBER,
        "messages": [{"role": "system", "content": system},
                     {"role": "user", "content": user}],
        "max_tokens": max_tokens,
        "temperature": 0.8,
        # Ember は既定だと reasoning が上限を使い切り本文が空になる（実測）。
        # reasoning.effort=high が効く制御として確認済みなので、常時これを送る。
        "reasoning": {"effort": "high"},
        # プライバシー既定：学習にデータを使わないプロバイダのみ許可
        "provider": {"data_collection": "deny"},
    }
    opener = urllib.request.build_opener(NoRedirect())
    t0 = time.time()
    d = None
    for attempt in range(4):
        req = urllib.request.Request(OPENROUTER_API, data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json",
                                              "Authorization": f"Bearer {key}"}, method="POST")
        try:
            with opener.open(req, timeout=600) as r:
                d = json.loads(r.read())
            break
        except Exception:
            if attempt == 3:
                raise
            time.sleep(5 * (attempt + 1))
    dt = time.time() - t0
    msg = d["choices"][0]["message"]
    text = (msg.get("content") or "").strip()
    raw_usage = d.get("usage") or {}
    details = raw_usage.get("completion_tokens_details") or {}
    usage = {"completion_tokens": raw_usage.get("completion_tokens"),
             "reasoning_tokens": details.get("reasoning_tokens"),
             "cost_usd": raw_usage.get("cost")}
    return text, usage, dt


def call(model, system, user, max_tokens=700):
    if model == "haiku":
        return call_haiku(system, user, max_tokens)
    if model == "ember":
        return call_ember(system, user, max_tokens)
    body = {
        "model": model,
        "messages": [{"role": "system", "content": system},
                     {"role": "user", "content": user}],
        "max_tokens": max_tokens,
        "temperature": 0.8,
    }
    # LLM サーバーへは直接つなぐ（環境のプロキシ設定は使わない。localhost が誤ってプロキシへ回らないように）。
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    t0 = time.time()
    d = None
    for attempt in range(4):
        req = urllib.request.Request(API, data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        try:
            with opener.open(req, timeout=600) as r:
                d = json.loads(r.read())
            break
        except Exception:
            if attempt == 3:
                raise
            time.sleep(5 * (attempt + 1))
    dt = time.time() - t0
    msg = d["choices"][0]["message"]
    text = (msg.get("content") or "").strip()
    usage = d.get("usage", {})
    return text, usage, dt


def pick_name(text, candidates):
    found = None
    for m in re.finditer("|".join(re.escape(c) for c in candidates), text or ""):
        found = m.group(0)
    return found


USAGE = """使い方: python3 werewolf10.py [seed] [dev_model_key] [--guest ember:名前] [--random-cast] [--peaceful-night1]
  seed          乱数シード（省略時 42）
  dev_model_key 全役をこのモデルにする開発モード（省略時は役ごとに別モデル）
  --guest       ember:プレイヤー名 で1席だけ Ember 1.1（OpenRouter 経由）に差し替える（テスト用ゲスト枠）
  --random-cast キャラ（名前・性格）は固定のまま、担当モデルを seed で抽選して割り当てる（モデルの顔ぶれは変えない）
  --peaceful-night1 初夜を平和にする（初夜は襲撃・守護なし、占いのみ。既定は初夜から襲撃あり＝本番仕様）
  --scenario    village（既定）か island（孤島編：島の文面・表示・出力値。進行ロジックは同じ）。環境変数 WEREWOLF_SCENARIO でも指定可（引数が優先）
  役職構成：人狼2・狂人1・占い師1・騎士1・狩人1・霊能者1・村人3（10人）
  狩人の道連れは、襲撃・処刑のどちらで死んでも発動します。道連れで死んだ人の役職は公開しません。"""


def _set_guest(spec):
    # --guest の値（ember:プレイヤー名）を検証して GUEST に登録する。対応バックエンドは ember のみ・1席だけ。
    if ":" not in spec:
        print(f"エラー: --guest は ember:プレイヤー名 の形で指定してください（指定値: {spec}）", file=sys.stderr)
        sys.exit(2)
    backend, name = spec.split(":", 1)
    if backend != "ember":
        print(f"エラー: --guest のバックエンドは ember のみ対応です（指定値: {backend}）", file=sys.stderr)
        sys.exit(2)
    if name not in [p[0] for p in PLAYERS]:
        print(f"エラー: --guest のプレイヤー名が存在しません（指定値: {name}）", file=sys.stderr)
        sys.exit(2)
    if GUEST and name not in GUEST:
        print("エラー: --guest は1席だけ指定できます", file=sys.stderr)
        sys.exit(2)
    GUEST[name] = backend


def parse_args(argv):
    seed = 42
    dev_model = None
    positional = []
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in ("-h", "--help"):
            print(USAGE)
            sys.exit(0)
        elif a == "--guest":
            if i + 1 >= len(argv):
                print("エラー: --guest には ember:プレイヤー名 を指定してください", file=sys.stderr)
                sys.exit(2)
            _set_guest(argv[i + 1])
            i += 2
            continue
        elif a.startswith("--guest="):
            _set_guest(a.split("=", 1)[1])
        elif a == "--random-cast":
            RANDOM_CAST["enabled"] = True
        elif a == "--peaceful-night1":
            PEACEFUL_NIGHT1["enabled"] = True
        elif a == "--no-peaceful-night1":
            PEACEFUL_NIGHT1["enabled"] = False
        elif a == "--scenario":
            if i + 1 >= len(argv):
                print("エラー: --scenario には village か island を指定してください", file=sys.stderr)
                sys.exit(2)
            SCENARIO["name"] = argv[i + 1].strip().lower()
            i += 2
            continue
        elif a.startswith("--scenario="):
            SCENARIO["name"] = a.split("=", 1)[1].strip().lower()
        elif a.startswith("-"):
            print(f"エラー: 不明なオプション {a}", file=sys.stderr)
            sys.exit(2)
        else:
            positional.append(a)
        i += 1
    if SCENARIO["name"] not in SCENARIOS:
        print(f"エラー: シナリオは village か island で指定してください（指定値: {SCENARIO['name']}）", file=sys.stderr)
        sys.exit(2)
    if len(positional) > 2:
        print("エラー: 引数が多すぎます", file=sys.stderr)
        sys.exit(2)
    if positional:
        try:
            seed = int(positional[0])
        except ValueError:
            print(f"エラー: seed は整数で指定してください（指定値: {positional[0]}）", file=sys.stderr)
            sys.exit(2)
    if len(positional) == 2:
        dev_model = positional[1]
    return seed, dev_model

def check_backends(model_of):
    # 使う席に必要なもの（Claude CLI、OpenRouter の API キー）が無ければ、試合を始める前に止める。
    # 試合の途中で落ちると、それまでの呼び出しが無駄になるため。乱数は消費しない。
    problems = []
    haiku = [n for n, m in model_of.items() if m == "haiku"]
    ember = [n for n, m in model_of.items() if m == "ember"]
    if haiku and claude_path() is None:
        problems.append(f"Claude CLI（{CLAUDE_CMD}）が見つかりません。Claude 席（haiku：{'、'.join(haiku)}）は使えません。"
                        "Claude Code をインストールしてログインするか、環境変数 WEREWOLF_CLAUDE_CMD で場所を指定してください。")
    if ember and not os.environ.get("OPENROUTER_API_KEY", "").strip():
        problems.append(f"環境変数 OPENROUTER_API_KEY が設定されていません。Ember 席（{'、'.join(ember)}）は使えません。")
    if problems:
        for p in problems:
            print("エラー: " + p, file=sys.stderr)
        print("（全席をローカルモデル1つで動かす開発モード：python3 werewolf10.py [seed] <モデルID>）", file=sys.stderr)
        sys.exit(2)


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]
    seed, dev_model = parse_args(argv)
    rng = random.Random(seed)
    names = [p[0] for p in PLAYERS]
    roles = ["人狼", "人狼", "狂人", "占い師", "騎士", "狩人", "霊能者", "村人", "村人", "村人"]
    rng.shuffle(roles)
    role_of = dict(zip(names, roles))
    model_of = {p[0]: (dev_model if dev_model else p[1]) for p in PLAYERS}
    for gname, gmodel in GUEST.items():
        model_of[gname] = gmodel
    random_cast = RANDOM_CAST["enabled"] and not dev_model
    if random_cast:
        shuffled_models = [p[1] for p in PLAYERS]
        rng.shuffle(shuffled_models)
        model_of = {p[0]: m for p, m in zip(PLAYERS, shuffled_models)}
        for gname, gmodel in GUEST.items():
            model_of[gname] = gmodel
    check_backends(model_of)   # 試合を始める前に、使う席の外部依存がそろっているか確かめる
    ISL = SCENARIO["name"] == "island"
    LIVE.scenario = SCENARIO["name"]

    def dn(role):
        # 表示用の役職名（island のときだけ島名。内部キー role_of は村版のまま）
        return ISLAND_ROLE[role] if ISL else role

    tone_of = {p[0]: p[2] for p in PLAYERS}
    if ISL:
        tone_of["レン"] = tone_of["レン"].replace("自分が占い師のときは、結果を早めに公表して村を導こうとする",
                                              "自分が火読みのときは、影の結果を早めに打ち明けて、みんなを導こうとする")
    wolves = [n for n in names if role_of[n] == "人狼"]
    madman = [n for n in names if role_of[n] == "狂人"][0]
    seer = [n for n in names if role_of[n] == "占い師"][0]
    knight = [n for n in names if role_of[n] == "騎士"][0]
    hunter = [n for n in names if role_of[n] == "狩人"][0]
    medium = [n for n in names if role_of[n] == "霊能者"][0]
    last_protected = None
    alive = list(names)
    seer_known = {}
    medium_known = {}
    medium_day = {}        # 霊能結果の対象者 -> 追放（処刑）された日（island の表示用）
    pending_medium = None  # その日に処刑された者。霊能結果は、その夜に霊能者へだけ届く。
    pending_day = None
    log = LiveList(on_change=LIVE.changed)   # 公開ログ（増えるたびに live/state.json を更新する）
    events = []  # GM記録（公開ログには出さない。人狼の襲撃提案の内訳・霊能結果の伝達など）
    stats = []
    day = 0
    winner = None
    # 勝者の値（JSON の winner・state.json・md に出る）。island では左右そろえた島名にする。
    village_winner, wolf_winner = ("漂流者側", "人喰い側") if ISL else ("村人陣営", "人狼")

    def short(model):
        if model == QWEN36:
            return "Qwen3.6 35B"
        if model == M27:
            return "27B"
        if model == M31:
            return "Gemma31B"
        if model == GEMMA:
            return "Gemma"
        if model == "ember":
            return "Ember"
        return model.split("/")[-1][:24]

    def sys_prompt_island(name):
        # 孤島編の指示文。内部キー（role_of の値）は村版のまま。
        role = role_of[name]
        base = (f"あなたは孤島の人狼ゲームのプレイヤー「{name}」です。あなたのペルソナ（性格・話し方）：{tone_of[name]}。"
                f"あなたの役職は「{dn(role)}」です。"
                + ("自分の正体も相方の名前も、いかなる場合も絶対に他人に明かさないでください（2日目以降も同じです）。" if role == "人狼" else
                   "自分の役職は、原則として他人に明かさないでください。"
                   "ただし2日目以降、場の状況を見て、自分の役職や夜に得た情報を公開した方が有利だと判断した場合は、明かしてもかまいません。"))
        first_attack = "2日目" if PEACEFUL_NIGHT1["enabled"] else "1日目"
        base += ("この島には10人が流れ着いています。役職は、人喰い2人、魅入られ1人、火読み1人、守り人1人、罠師1人、波読み1人、漂流者3人です。"
                 f"人喰い：島の怪物で、流れ着いた人に成り代わっています。相方が誰かは人喰い同士だけが知っています。{first_attack}の夜から、毎晩1人を襲います。"
                 "魅入られ：人喰いに心を奪われた人間です。人喰いが誰かは知りませんが、人喰い側の勝ちを願っています。"
                 "火読み：毎晩1人を選び、焚き火の前でその人の影を確かめます。影が映らなければ人喰いです。"
                 "守り人：毎晩1人の寝床を見張り、その人を人喰いから守ります。自分を守ることもできます。同じ人を2晩続けて守ることはできません。"
                 "罠師：倒れたとき（襲われても、追放されても）、最期に罠を作動させて1人を道連れにします。"
                 "波読み：前の日に追放された人が人喰いだったかどうかを、波から読み取ります。"
                 "漂流者：特別な力はありません。"
                 "昼には全員が話し、投票で1人を追放します。票が最も多い人が筏に乗せられ、沖へ送り出されます。同票ならくじで決まります。"
                 "追放された人の役職はみんなに知らされます。罠師の道連れで倒れた人の役職は知らされません。"
                 "人喰いが2人とも島からいなくなれば、漂流者側（漂流者・火読み・守り人・罠師・波読み）の勝ちです。"
                 "人喰いの数が、人喰い以外の生存者と同数以上になれば、人喰い側（人喰い・魅入られ）の勝ちです。"
                 "魅入られは人間ですが、人喰い側が勝てば勝ちです。"
                 + ("1日目の夜は、人喰いも守り人も動かず、火読みだけが動きます。" if PEACEFUL_NIGHT1["enabled"] else ""))
        if role == "人狼":
            partner = [n for n in wolves if n != name][0]
            base += (f"あなたは人喰いです。もう1人の人喰いは {partner} です（魅入られが誰かは知りません）。"
                     "昼は漂流者のふりをして話し合いに加わり、人喰いだと疑われないようにしてください。自分が人喰いであることも、相方の名前も、絶対に明かしてはいけません。"
                     "夜には2人の人喰いが各自に襲撃先を提案し、一致すればその相手、食い違えば抽選で襲撃先が決まります。"
                     "ただし守り人に見張られている寝床の人は襲えません。")
        elif role == "狂人":
            base += ("あなたは魅入られです。人喰いに心を奪われた人間で、人喰いが誰かは知りません。人喰い側が勝てば、あなたも勝ちです。"
                     "火読みに影を確かめられると「人喰いではない」と出て、波読みにも「人喰いではなかった」と伝わります。"
                     "話し合いを、人喰いに有利な方向へそっと誘導してください。")
        elif role == "占い師":
            known = "、".join(f"{k}：{v}" for k, v in seer_known.items()) or "まだ無し"
            base += ("あなたは火読みです。毎晩1人を選び、焚き火の前でその人の影を確かめます。影が映らなければ人喰いです"
                     "（魅入られは人間なので、影が映ります）。"
                     f"これまでに確かめた結果：{known}。結果を打ち明けるかどうかは自分の判断で。")
        elif role == "騎士":
            base += ("あなたは守り人です。毎晩、生存者1人（自分も可）の寝床の前で見張り、その人を人喰いから守ります。"
                     "見張った相手はその夜の襲撃では倒れません。同じ人を2晩続けて守ることはできません。"
                     f"前夜に見張った相手：{last_protected or 'まだ無し'}。")
        elif role == "狩人":
            base += ("あなたは罠師です。あなたが倒れたとき（人喰いに襲われても、追放されても）、最期に仕掛けた罠を作動させ、"
                     "生存者の中から1人を道連れにできます。道連れで倒れた人の役職は、みんなには知らされません。")
        elif role == "霊能者":
            known = "、".join(f"{medium_day[k]}日目に追放された{k}：{v}" for k, v in medium_known.items()) or "まだ無し"
            base += ("あなたは波読みです。追放された人を乗せた筏は、波が運んでいきます。"
                     "その波から、追放された人が人喰いだったかどうかを読み取れます。"
                     f"これまでの知らせ：{known}。")
        else:
            base += "あなたは漂流者です。特別な力はありません。話し合いと投票で人喰いを見つけ出してください。"
        return base

    def sys_prompt(name):
        if ISL:
            return sys_prompt_island(name)
        base = (f"あなたは人狼ゲームのプレイヤー「{name}」です。あなたのペルソナ（性格・話し方）：{tone_of[name]}。"
                f"あなたの役職は「{role_of[name]}」です。役職は絶対に他人に明かしてはいけません"
                f"（占い師も、吊られそうな時以外は伏せてください）。")
        base += ("この村の構成は人狼2・狂人1・占い師1・騎士1・狩人1・霊能者1・村人3です。"
                 "人狼が全滅すれば村人陣営の勝ち、人狼の数がそれ以外の生存者と同数以上になれば人狼側の勝ちです。"
                 "狂人は人間ですが、人狼側が勝てば狂人の勝ちでもあります。"
                 + ("初夜は襲撃がなく、占いだけが行われます。" if PEACEFUL_NIGHT1["enabled"] else "初夜から襲撃があります。"))
        if role_of[name] == "人狼":
            partner = [n for n in wolves if n != name][0]
            base += (f"あなたは人狼です。相方の人狼は {partner} です（狂人が誰かは知りません）。"
                     "村人陣営に正体がバレないよう、村人のふりをして話してください。"
                     "夜には2人の人狼が各自に襲撃先を提案し、一致すればその相手、食い違えば抽選で襲撃先が決まります。"
                     "ただし騎士に守られた相手は襲えません。")
        elif role_of[name] == "狂人":
            base += ("あなたは狂人です。誰が人狼かは知りませんが、人狼側が勝てばあなたの勝ちです。"
                     "占い師に占われると人間（白）と判定され、霊能者にも「人狼ではなかった」と伝わります。"
                     "村の議論を、人狼に有利な方向へそっと誘導してください。")
        elif role_of[name] == "占い師":
            known = "、".join(f"{k}は{v}" for k, v in seer_known.items()) or "まだ無し"
            base += (f"あなたは占い師です。毎夜1人を占い、人狼かどうかが分かります（狂人は人間と出ます）。"
                     f"これまでの占い結果：{known}。結果の公表は自分の判断で。")
        elif role_of[name] == "騎士":
            base += (f"あなたは騎士です。毎夜、生存者1人（自分も可）を選んで守れます。"
                     f"守った相手はその夜の襲撃では死にません。同じ人を2晩続けて守ることはできません。"
                     f"前夜に守った相手：{last_protected or 'まだ無し'}。")
        elif role_of[name] == "狩人":
            base += ("あなたは狩人です。襲撃・処刑のどちらで死んでも、その場で生存者1人を道連れにできます。"
                     "道連れで死んだ人の役職は公開されません。")
        elif role_of[name] == "霊能者":
            known = "、".join(f"{k}は{v}" for k, v in medium_known.items()) or "まだ無し"
            base += (f"あなたは霊能者です。その日に処刑された者が人狼だったかどうかが、その夜にあなただけに分かります。"
                     f"これまでの霊能結果：{known}。")
        return base

    def public_log():
        return "\n".join(log) if log else "（まだ何も起きていません）"

    def ask(name, user, kind="discussion"):
        budget = budget_for(model_of[name], kind)
        text, usage, dt = call(model_of[name], sys_prompt(name), user, budget)
        retries = 0
        if len(text) == 0:
            # 空応答時は全モデル共通で1回だけリトライする。
            # それでも空なら従来どおり沈黙／抽選フォールバックに委ねる。
            retries = 1
            text2, usage2, dt2 = call(model_of[name], sys_prompt(name), user, budget)
            dt += dt2
            if len(text2) > 0:
                text, usage = text2, usage2
        ct = usage.get("completion_tokens")
        stats.append({"player": name, "model": short(model_of[name]),
                      "kind": kind, "budget": budget,
                      "sec": round(dt, 1),
                      "completion_tokens": ct,
                      "reasoning_tokens": usage.get("reasoning_tokens"),
                      "content_chars": len(text), "raw_head": text[:160],
                      "empty": len(text) == 0, "retries": retries,
                      "hit_cap": ct is not None and ct >= budget,
                      "fallback": False, "chosen": None,
                      "cost_usd": usage.get("cost_usd")})
        return text

    ask = LIVE.wrap_ask(ask)   # 呼び出しの前後で state.json を更新（例外でも thinking を消す）

    def choose(text, cands):
        # 名前が拾えなければランダムな合法手にフォールバックする。
        # 直前の stats に fallback と実際に選ばれた名前を記録する。
        picked = pick_name(text, cands)
        if picked is None:
            picked = rng.choice(cands)
            stats[-1]["fallback"] = True
        stats[-1]["chosen"] = picked
        return picked

    def check_winner():
        # 死者が出るたびに呼ぶ。狂人は人数パリティでは非人狼側として数える。
        w = sum(1 for n in alive if role_of[n] == "人狼")
        if w == 0:
            return village_winner
        if w >= len(alive) - w:
            return wolf_winner
        return None

    def hunter_shot():
        # 狩人の道連れは襲撃・処刑のどちらで死んでも発動する。
        cands = list(alive)
        if not cands:
            return
        if ISL:
            ask_text = (f"あなたは倒れました。罠師の力で、最期に罠を作動させます。道連れにする相手を1人選んでください。候補：{'、'.join(cands)}。"
                        f"理由を短く述べてから、最後に「道連れ：名前」の形で書いてください。")
        else:
            ask_text = (f"あなたは死亡しました。狩人の能力で、道連れにする相手を1人選んでください。候補：{'、'.join(cands)}。"
                        f"理由を短く述べてから、最後に「道連れ：名前」の形で書いてください。")
        t = ask(hunter, ask_text, "action")
        picked = pick_name(t, cands)
        if picked is None:
            # 空応答・読み取り失敗時はシード付き抽選で代替し、その旨をログに残す。
            picked = rng.choice(cands)
            stats[-1]["fallback"] = True
            if ISL:
                log.append(f"（罠師の{hunter}さんが道連れの相手を選べなかったため、くじで{picked}さんに決まりました）")
                events.append(f"{day}日目：罠師 {hunter} の道連れは応答から読み取れず、抽選で {picked} に決定")
            else:
                log.append(f"（狩人の道連れの選択が得られなかったため、抽選で {picked} に決まりました）")
                events.append(f"{day}日目：狩人 {hunter} の道連れは応答から読み取れず、抽選で {picked} に決定")
        stats[-1]["chosen"] = picked
        alive.remove(picked)
        # 道連れで死んだ人の役職は公開しない（処刑者本人のみ公開）。役職は GM記録にだけ残す。
        if ISL:
            log.append(f"罠師の{hunter}さんが最期に仕掛けていた罠が作動し、{picked}さんが巻き込まれて倒れました。")
            events.append(f"{day}日目：罠師 {hunter} が {picked}（{dn(role_of[picked])}）を道連れにした")
        else:
            log.append(f"狩人 {hunter} の道連れで、{picked} が死亡しました。")
            events.append(f"{day}日目：狩人 {hunter} が {picked}（{role_of[picked]}）を道連れにした")

    # 観戦画面：試合開始（役職・生存者・log・stats・表示名がそろった後、最初の公開ログ行の前）
    LIVE.bind(seed=seed,
              players=lambda: [{"name": n, "model": short(model_of[n]), "persona": tone_of[n]} for n in names],
              log=lambda: log, stats=lambda: stats, alive=lambda: alive,
              role_of=lambda: {n: dn(r) for n, r in role_of.items()})   # 観戦画面には表示名（island なら島名）を渡す
    LIVE.start()

    if ISL:
        log.append("嵐で船が沈み、10人は名もない島の浜辺に流れ着きました。この中の2人は、すでに島の怪物「人喰い」に成り代わられています。"
                   "救助の船が来る前に、話し合いで人喰いを見つけ出し、筏に乗せて島から追放してください。")
        log.append(f"参加者：{'、'.join(names)}。役職は人喰い2・魅入られ1・火読み1・守り人1・罠師1・波読み1・漂流者3。")
    else:
        log.append(f"参加者：{'、'.join(names)}。役職は人狼2・狂人1・占い師1・騎士1・狩人1・霊能者1・村人3。")
    while winner is None and day < 8:
        day += 1
        LIVE.phase("night")   # 観戦画面：夜の処理（霊能・襲撃・守護・占い）の先頭
        # 霊能：前日に処刑された者が人狼だったかどうかを、この夜に霊能者へだけ届ける。
        if pending_medium is not None:
            is_w = role_of[pending_medium] == "人狼"
            if ISL:
                res = "人喰いだった" if is_w else "人喰いではなかった"
            else:
                res = "人狼だった" if is_w else "人狼ではなかった"
            if medium in alive:
                medium_known[pending_medium] = res
                medium_day[pending_medium] = pending_day
                if ISL:
                    events.append(f"夜{day}：波読み {medium} は、追放された {pending_medium} が「{res}」という波の知らせを受けた")
                else:
                    events.append(f"夜{day}：霊能者 {medium} は、処刑された {pending_medium} が「{res}」と知った")
            else:
                if ISL:
                    events.append(f"夜{day}：追放された {pending_medium} の波の知らせは「{res}」だったが、波読みは既に倒れていた")
                else:
                    events.append(f"夜{day}：処刑された {pending_medium} の霊能結果は「{res}」だったが、霊能者は既に死亡していた")
            pending_medium = None
        peaceful = day == 1 and PEACEFUL_NIGHT1["enabled"]
        if peaceful:
            # 初夜平和（--peaceful-night1）：襲撃・守護はなく、占いだけが行われる。
            if ISL:
                log.append(f"{day}日目の朝：昨夜は静かな夜で、誰も襲われませんでした。人喰いたちは、まだ新しい体になじんでいないようです。")
            else:
                log.append(f"{day}日目の朝：昨夜は平和な夜で、誰も襲われませんでした。")
        else:
            victim = None
            protected = None
            live_wolves = [n for n in wolves if n in alive]
            if live_wolves:
                # 人狼の襲撃：各人狼が独立に提案する（互いの提案は見えない）。
                # 相方と自分は候補に入らない。一致すればその相手、不一致ならシード付き抽選。
                proposals = {}
                for wname in live_wolves:
                    cands = [n for n in alive if role_of[n] != "人狼"]
                    t = ask(wname, f"【夜{day}】今夜襲う相手を1人選んでください。候補：{'、'.join(cands)}。"
                                   f"理由を短く述べてから、最後に「襲撃：名前」の形で書いてください。", "action")
                    proposals[wname] = choose(t, cands)
                plist = [proposals[w] for w in live_wolves]
                if len(plist) == 1:
                    victim = plist[0]
                    events.append(f"夜{day}：{'人喰い' if ISL else '人狼'}の襲撃提案 {live_wolves[0]}→{victim}（生存{'人喰い' if ISL else '人狼'}1人）→襲撃先 {victim}")
                elif plist[0] == plist[1]:
                    victim = plist[0]
                    events.append(f"夜{day}：{'人喰い' if ISL else '人狼'}の襲撃提案 {live_wolves[0]}→{plist[0]}、{live_wolves[1]}→{plist[1]}。一致→襲撃先 {victim}")
                else:
                    victim = rng.choice(plist)
                    events.append(f"夜{day}：{'人喰い' if ISL else '人狼'}の襲撃提案 {live_wolves[0]}→{plist[0]}、{live_wolves[1]}→{plist[1]}。不一致のため抽選→襲撃先 {victim}")
            if knight in alive:
                kcands = [n for n in alive if n != last_protected] or list(alive)
                if ISL:
                    ask_k = (f"【夜{day}】今夜見張る寝床の相手を1人選んでください（自分も可、前夜と同じ人は不可）。候補：{'、'.join(kcands)}。"
                             f"理由を短く述べてから、最後に「守護：名前」の形で書いてください。")
                else:
                    ask_k = (f"【夜{day}】今夜守る相手を1人選んでください。候補：{'、'.join(kcands)}。"
                             f"理由を短く述べてから、最後に「守護：名前」の形で書いてください。")
                t = ask(knight, ask_k, "action")
                protected = choose(t, kcands)
            last_protected = protected
            if victim is not None:
                if protected is not None and victim == protected:
                    if ISL:
                        log.append(f"{day}日目の朝：昨夜は人喰いが動きましたが、守り人の見張りのおかげで誰も倒れませんでした。")
                        events.append(f"夜{day}：守り人 {knight} が {protected} を見張り、襲撃は失敗した")
                    else:
                        log.append(f"{day}日目の朝：昨夜は襲撃がありましたが、騎士の守護により誰も犠牲になりませんでした。")
                        events.append(f"夜{day}：騎士 {knight} が {protected} を守り、襲撃は失敗した")
                else:
                    alive.remove(victim)
                    if ISL:
                        log.append(f"{day}日目の朝：{victim}さんが、寝床で冷たくなっているのが見つかりました。")
                    else:
                        log.append(f"{day}日目の朝：{victim} が無残な姿で発見されました。")
                    events.append(f"夜{day}：{victim} が襲撃で{'倒れた' if ISL else '死亡'}（{'見張り先' if ISL else '守護先'}：{protected or 'なし'}）")
                    # 狩人は襲撃で死んでも道連れできる。勝敗判定は道連れの後。
                    if victim == hunter:
                        hunter_shot()
                    winner = check_winner()
        if winner is not None:
            break
        if seer in alive:
            cands = [n for n in alive if n != seer and n not in seer_known]
            if cands:
                if ISL:
                    ask_s = (f"【夜{day}】今夜、焚き火の前で影を確かめる相手を1人選んでください。候補：{'、'.join(cands)}。"
                             f"最後に「占い：名前」の形で書いてください。")
                else:
                    ask_s = (f"【夜{day}】今夜占う相手を1人選んでください。候補：{'、'.join(cands)}。"
                             f"最後に「占い：名前」の形で書いてください。")
                t = ask(seer, ask_s, "action")
                target = choose(t, cands)
                # 狂人は人狼ではないので「村人」（白）と出る。island では「人喰いではない」（影が映った）。
                if ISL:
                    seer_known[target] = ("人喰い（影が映らなかった）" if role_of[target] == "人狼"
                                          else "人喰いではない（影が映った）")
                else:
                    seer_known[target] = "人狼" if role_of[target] == "人狼" else "村人"
        LIVE.phase("day")     # 観戦画面：占い（朝の発表の後に呼ばれる夜の行動）の後、議論開始行の前
        if ISL:
            log.append(f"{day}日目の議論を始めます。焚き火のまわりに、生き残った{len(alive)}人が集まりました。生存者：{'、'.join(alive)}。")
        else:
            log.append(f"{day}日目の議論を始めます。生存者：{'、'.join(alive)}。")
        speak_order = list(alive)
        rng.shuffle(speak_order)
        log.append(f"（発言順：{'、'.join(speak_order)}）")
        for name in speak_order:
            user = (f"現在の公開ログ：\n{public_log()}\n\n"
                    f"{name}の発言です。100文字以内で、自分の考え（誰が怪しいか等）を述べてください。")
            if not ISL:
                user += "自分の役職は明かさないでください。"
            elif day >= 2 and role_of[name] == "人狼":
                # 2日目以降：人喰い席には名乗り誘導を出さず、自白禁止を出す。
                user += ("あなたは人喰いです。自分の正体は絶対に明かしてはいけません。自白は敗北に直結します。相方の名前も出してはいけません。"
                         "他の人が名乗った場合は、正体が割れない範囲で村の役職のふりをするなどして対応してください。")
            elif day >= 2:
                # 2日目以降：人喰い以外には、名乗ってもよいという誘導を足す。
                user += ("役職を名乗る（カミングアウトする）ことは、このゲームでは有効な手段のひとつです。"
                         "場の状況を見て、自分の役職や夜に得た情報（火読みの結果など）を公開した方が有利だと判断したら、発言の中で名乗ってください。"
                         "名乗らない選択も自由です。")
            else:
                user += "自分の役職は明かさないでください。"
            t = ask(name, user)
            t = re.sub(r"\s+", " ", t)[:220]
            log.append(f"{name}：{t}")
        votes = {}
        for name in list(alive):
            cands = [n for n in alive if n != name]
            user = (f"現在の公開ログ：\n{public_log()}\n\n"
                    f"投票です。{'人喰い' if ISL else '人狼'}だと思う人を1人選び、理由を短く述べてから、"
                    f"最後に「投票：名前」の形で書いてください。候補：{'、'.join(cands)}。")
            t = ask(name, user, "action")
            v = choose(t, cands)
            votes[name] = v
            log.append(f"{name} は {v} に投票しました。")
        tally = {}
        for v in votes.values():
            tally[v] = tally.get(v, 0) + 1
        top = max(tally.values())
        executed = rng.choice([n for n, c in tally.items() if c == top])
        alive.remove(executed)
        if ISL:
            log.append(f"投票の結果、{executed}さんが追放されました。筏に乗せられ、沖へ送り出された{executed}さんは「{dn(role_of[executed])}」でした。")
        else:
            log.append(f"投票の結果、{executed} が処刑されました。{executed} の役職は「{role_of[executed]}」でした。")
        pending_medium = executed
        pending_day = day
        if executed == hunter:
            hunter_shot()
        winner = check_winner()

    if pending_medium is not None:
        if ISL:
            res = "人喰いだった" if role_of[pending_medium] == "人狼" else "人喰いではなかった"
            events.append(f"終了時：追放された {pending_medium} の波の知らせは「{res}」（夜を待たずに試合が終了したため波読みへは未伝達）")
        else:
            res = "人狼だった" if role_of[pending_medium] == "人狼" else "人狼ではなかった"
            events.append(f"終了時：処刑された {pending_medium} の霊能結果は「{res}」（夜を待たずに試合が終了したため霊能者へは未伝達）")
    roles_line = "、".join(f"{n}＝{dn(role_of[n])}" for n in names)
    if ISL and winner == village_winner:
        log.append("人喰いは2人とも島からいなくなりました。その夜、残った人たちが上げたのろしに救助の船が気づきます。漂流者側の勝利です。")
    elif ISL and winner == wolf_winner:
        log.append("人喰いと、人喰い以外の生存者が同じ数になりました。焚き火は消え、もう誰も人喰いを止められません。人喰い側の勝利です。")
    log.append(f"勝者：{winner}。役職内訳：{roles_line}。")
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    if ISL:
        md_head = [f"# LLM人狼（10人制・孤島編） ログ（seed={seed}）", "",
                   f"- 人喰い：{'・'.join(wolves)}／魅入られ：{madman}／火読み：{seer}／守り人：{knight}／罠師：{hunter}／波読み：{medium}"]
    else:
        md_head = [f"# LLM人狼（10人制） ログ（seed={seed}）", "",
                   f"- 人狼：{'・'.join(wolves)}／狂人：{madman}／占い師：{seer}／騎士：{knight}／狩人：{hunter}／霊能者：{medium}"]
    md = md_head + [
          f"- 配役：" + "、".join(f"{n}＝{dn(role_of[n])}（{short(model_of[n])}）" for n in names),
          f"- 勝者：{winner}（{day}日目で終了）",
          f"- 初夜：{'平和（襲撃・守護なし、占いのみ）' if PEACEFUL_NIGHT1['enabled'] else '襲撃あり'}", ""]
    if random_cast:
        md.append("- モデル配役（--random-cast、seed抽選）：" + "、".join(f"{n}＝{short(model_of[n])}" for n in names))
    md += [f"- {line}" for line in log]
    md += ["", "## GM記録（公開ログには含まれない情報）"] + [f"- {e}" for e in events]
    summary = {"calls": len(stats),
               "empty": sum(1 for s in stats if s["empty"]),
               "retries": sum(1 for s in stats if s.get("retries")),
               "hit_cap": sum(1 for s in stats if s["hit_cap"]),
               "fallback": sum(1 for s in stats if s["fallback"]),
               "total_sec": round(sum(s["sec"] for s in stats), 1)}
    md += ["", "## 計測", f"- 呼び出し回数：{summary['calls']}",
           f"- 合計時間：{summary['total_sec']} 秒",
           f"- 空発言：{summary['empty']}／リトライ：{summary['retries']}／上限到達：{summary['hit_cap']}／フォールバック：{summary['fallback']}"]
    for s in stats:
        flags = "".join(f" [{k}]" for k, v in
                        (("空", s["empty"]), ("再", bool(s.get("retries"))), ("上限", s["hit_cap"]), ("FB", s["fallback"])) if v)
        md.append(f"  - {s['player']}({s['model']}/{s['kind']}/予算{s['budget']}): {s['sec']}秒, "
                  f"completion={s['completion_tokens']}, reasoning={s['reasoning_tokens']}{flags}")
    prefix = os.path.join(LOG_DIR, "werewolf10-log")
    os.makedirs(LOG_DIR, exist_ok=True)
    fsuffix = "-island" if ISL else ""   # island の出力ファイル名には -island を付ける（村版は従来どおり）
    path = f"{prefix}-{stamp}{fsuffix}.md"
    open(path, "w", encoding="utf-8").write("\n".join(md))
    composition = {"人狼": 2, "狂人": 1, "占い師": 1, "騎士": 1, "狩人": 1, "霊能者": 1, "村人": 3}
    json.dump({"seed": seed, "game": "werewolf10", "scenario": SCENARIO["name"],
               "composition": {dn(k): v for k, v in composition.items()},
               "roles": {n: dn(r) for n, r in role_of.items()}, "winner": winner, "days": day,
               "random_cast": random_cast,
               "peaceful_night1": PEACEFUL_NIGHT1["enabled"],
               "night1_attack": not PEACEFUL_NIGHT1["enabled"],
               "models": {n: short(model_of[n]) for n in names},
               "budgets": {short(m): b for m, b in BUDGETS.items()},
               "summary": summary, "log": log, "events": events, "stats": stats},
              open(f"{prefix}-{stamp}{fsuffix}.json", "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    LIVE.finish(winner=winner)   # 観戦画面：md/json を書いた後
    print("\n".join(md))


main = LIVE.wrap_game(main)   # 観戦画面：途中で落ちても done（aborted）にする


if __name__ == "__main__":
    main()
