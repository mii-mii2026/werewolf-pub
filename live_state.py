"""live_state.py — 人狼ハーネスのライブ配信用スナップショット書き出し（標準ライブラリのみ）。

SPDX-License-Identifier: Apache-2.0
werewolf10.py から import して使う。
既存の試合進行・md/json 出力には触れない（log/stats の中身は一切書き換えない）。

state.json の形（version 1）:
{
  "version": 1,
  "game_id": "<開始時刻>-<seed>",   # 新しい試合の判定用
  "status": "playing" | "done",
  "seed": ...,
  "seq": 連番（書き出すたびに +1）,
  "started_at": epoch秒, "updated_at": epoch秒,
  "phase": "night" | "day" | null,    # LIVE.phase() を呼んだ場合のみ
  "players": [{"name","model","persona","alive","portrait"}],
  "log": [公開ログの行...],
  "stats": [計測の写し。夜の行動とみなした項目は chosen を null にし secret=true を付ける],
  "thinking": {"player","kind","since"} | null,
  "roles": {名前: 役職}            # ネタバレ（分離キー）
  "night_actions": [{"index","player","model","kind","chosen","log_index","phase"}],  # ネタバレ（分離キー）
  "winner": ... | null, "aborted": bool   # finish() 時のみ意味を持つ
}
"""
from __future__ import annotations

import functools
import inspect
import json
import os
import sys
import tempfile
import time

STATE_VERSION = 1


class LiveList(list):
    """増えたら（変わったら）コールバックを呼ぶ list。

    list のサブクラスなので json.dump・スライス・len・反復などは普通の list と同じ。
    既存の `log = []` を `log = LiveList(on_change=LIVE.changed)` に替えるためのもの。
    """

    def __init__(self, iterable=(), on_change=None):
        super().__init__(iterable)
        self._on_change = on_change

    def _notify(self):
        cb = self._on_change
        if cb is not None:
            cb()

    def append(self, item):
        super().append(item)
        self._notify()

    def extend(self, items):
        super().extend(items)
        self._notify()

    def insert(self, index, item):
        super().insert(index, item)
        self._notify()

    def __iadd__(self, items):
        super().extend(items)
        self._notify()
        return self

    def __setitem__(self, key, value):
        super().__setitem__(key, value)
        self._notify()

    def __delitem__(self, key):
        super().__delitem__(key)
        self._notify()

    def clear(self):
        super().clear()
        self._notify()


def _value(x):
    """引数が呼び出し可能ならその戻り値、そうでなければそのまま。"""
    return x() if callable(x) else x


def atomic_write_json(path: str, obj, fsync: bool = True) -> None:
    """同じフォルダの一時ファイルに書いてから os.replace で差し替える（原子的書き換え）。"""
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    data = json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8")
    fd, tmp = tempfile.mkstemp(prefix=".state-", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            if fsync:
                os.fsync(f.fileno())
        # Linux では os.replace は常に原子的。Windows で読み手が開いている瞬間だけ
        # PermissionError になることがあるので、少し待って数回やり直す。
        for attempt in range(10):
            try:
                os.replace(tmp, path)
                break
            except PermissionError:
                if attempt == 9:
                    raise
                time.sleep(0.02)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


class LiveState:
    """試合の状態を live/state.json に書き出す。

    失敗しても試合は止めない（警告を一度だけ stderr に出して続行）。
    """

    def __init__(self, live_dir: str = "live", portraits: dict | None = None,
                 enabled: bool = True, fsync: bool = True):
        self.live_dir = live_dir
        self.path = os.path.join(live_dir, "state.json")
        self.portraits = dict(portraits or {})
        self.enabled = enabled
        self.fsync = fsync
        self._bound = False
        self.scenario = None   # 任意：シナリオ名（"village" / "island"）。観戦画面がスキンの切り替えに使う
        self._seq = 0
        self._warned = False
        self._thinking = None
        self._phase = None
        self._status = "playing"
        self._winner = None
        self._aborted = False
        self._started_at = None
        self._stats_meta: dict[int, dict] = {}   # stats の添字 -> {phase, log_index}
        self._stats_seen = 0
        self._players = self._log = self._stats = self._alive = self._roles = self._seed = None

    # ---- 試合との結びつけ -------------------------------------------------
    def bind(self, *, seed, players, log, stats, alive, role_of):
        """試合の変数を結びつける。各引数は値そのもの、または引数なしで値を返す関数。

        players: [{"name":..., "model":..., "persona":...}, ...] のリスト（人数は任意。10人以上も可）
        alive:   生存者の名前のリスト（または Player オブジェクトのリストでも name 属性を読む）
        role_of: {名前: 役職}
        """
        self._seed, self._players, self._log = seed, players, log
        self._stats, self._alive, self._roles = stats, alive, role_of
        self._bound = True
        self._stats_seen = len(_value(stats) or [])

    def start(self):
        """試合開始時に呼ぶ。status=playing で書き出す。"""
        self._started_at = time.time()
        self._status = "playing"
        self._thinking = None
        self._phase = None
        self._winner = None
        self._aborted = False
        self._stats_meta = {}
        self._stats_seen = len(_value(self._stats) or []) if self._bound else 0
        self.write()

    def phase(self, name: str | None):
        """任意：夜・昼の区切りで呼ぶ（"night" / "day"）。夜の行動の判定に使う。"""
        self._phase = name
        self.write()

    def changed(self):
        """公開ログが増えたときに LiveList から呼ばれる。"""
        self._note_new_stats()
        self.write()

    def before_ask(self, player, kind):
        self._note_new_stats()
        self._thinking = {"player": player, "kind": kind, "since": round(time.time(), 3)}
        self.write()

    def after_ask(self, player, kind):
        self._thinking = None
        self._note_new_stats()
        self.write()

    def wrap_ask(self, fn):
        """ask(name, user, kind) を包む。呼び出しの前後で書き出し、例外でも thinking を消す。"""
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            name = kwargs.get("name", args[0] if len(args) > 0 else None)
            kind = kwargs.get("kind", args[2] if len(args) > 2 else None)
            if kind is None:
                # 省略時は包んだ関数側の既定値（例 "discussion"）を使う
                try:
                    d = inspect.signature(fn).parameters["kind"].default
                    kind = None if d is inspect.Parameter.empty else d
                except (KeyError, ValueError, TypeError):
                    kind = None
            self.before_ask(name, kind)
            try:
                return fn(*args, **kwargs)
            finally:
                self.after_ask(name, kind)
        wrapper.__live_wrapped__ = True
        return wrapper

    def wrap_game(self, fn):
        """試合を回す関数（main など）を包む。例外で落ちたら aborted=True で done にし、
        finish() を呼ばずに戻った場合も done にする。例外はそのまま再送出する。"""
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            try:
                result = fn(*args, **kwargs)
            except BaseException:
                if self._started_at is not None and self._status == "playing":
                    self.finish(aborted=True)
                raise
            if self._started_at is not None and self._status == "playing":
                self.finish()
            return result
        return wrapper

    def finish(self, winner=None, aborted: bool = False):
        """試合終了時（md/json を書いた後）に呼ぶ。status=done。"""
        self._thinking = None
        self._note_new_stats()
        self._status = "done"
        self._winner = winner
        self._aborted = aborted
        self.write()

    # ---- 内部 ---------------------------------------------------------------
    def _note_new_stats(self):
        """新しく増えた stats の項目に、その時点の phase と公開ログの長さを記録する。

        stats の辞書そのものには触らない（既存の json 出力を変えないため）。
        """
        if not self._bound:
            return
        stats = _value(self._stats) or []
        log = _value(self._log) or []
        for i in range(self._stats_seen, len(stats)):
            self._stats_meta[i] = {"phase": self._phase, "log_index": len(log)}
        self._stats_seen = len(stats)

    def _is_secret(self, index: int, entry: dict) -> bool:
        """夜の行動として隠すかどうか。

        - kind が "action" 以外（discussion など）は公開。
        - phase() で "day" と明示された行動（投票など）は公開。
        - "night" と明示された行動、および phase 不明の行動は隠す（安全側）。
        """
        if not isinstance(entry, dict) or entry.get("kind") != "action":
            return False
        phase = self._stats_meta.get(index, {}).get("phase")
        return phase != "day"

    def snapshot(self) -> dict:
        stats = list(_value(self._stats) or []) if self._bound else []
        log = list(_value(self._log) or []) if self._bound else []
        alive_raw = _value(self._alive) or [] if self._bound else []
        alive_names = {getattr(a, "name", a) for a in alive_raw}
        players = []
        for p in (_value(self._players) or [] if self._bound else []):
            if not isinstance(p, dict):
                p = {"name": getattr(p, "name", str(p)),
                     "model": getattr(p, "model", None),
                     "persona": getattr(p, "persona", None)}
            name = p.get("name")
            players.append({
                "name": name,
                "model": p.get("model"),
                "persona": p.get("persona"),
                "alive": name in alive_names,
                "portrait": p.get("portrait") or self.portraits.get(name),
            })
        public_stats, night_actions = [], []
        for i, s in enumerate(stats):
            if self._is_secret(i, s):
                c = dict(s)          # 写しを作る（元の stats は変えない）
                c["chosen"] = None
                c["secret"] = True
                public_stats.append(c)
                meta = self._stats_meta.get(i, {})
                night_actions.append({
                    "index": i,
                    "player": s.get("player"),
                    "model": s.get("model"),
                    "kind": s.get("kind"),
                    "chosen": s.get("chosen"),
                    "log_index": meta.get("log_index"),
                    "phase": meta.get("phase"),
                })
            else:
                public_stats.append(dict(s) if isinstance(s, dict) else s)
        seed = _value(self._seed) if self._bound else None
        started = self._started_at or time.time()
        return {
            "version": STATE_VERSION,
            "scenario": self.scenario,
            "game_id": f"{int(started * 1000)}-{seed}",
            "status": self._status,
            "seed": seed,
            "seq": self._seq,
            "started_at": round(started, 3),
            "updated_at": round(time.time(), 3),
            "phase": self._phase,
            "players": players,
            "log": log,
            "stats": public_stats,
            "thinking": self._thinking,
            "roles": dict(_value(self._roles) or {}) if self._bound else {},
            "night_actions": night_actions,
            "winner": self._winner,
            "aborted": self._aborted,
        }

    def write(self):
        if not self.enabled:
            return
        try:
            self._seq += 1
            atomic_write_json(self.path, self.snapshot(), fsync=self.fsync)
        except Exception as e:  # 書き出しの失敗で試合を止めない
            if not self._warned:
                print(f"[live] state.json を書けませんでした（試合は続行します）: {e!r}",
                      file=sys.stderr)
                self._warned = True
