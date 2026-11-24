"""Cycle-5 Phase-4: can learning predict class worth-probing from PRE-DECISION features better than the
deterministic baseline, with transfer across application FAMILIES? Pure-Python (no numpy/sklearn).

Three things:
  (1) IMPOSSIBILITY PROOF (instance level). A collapse class exists BECAUSE its sibling links are identical
      after instance-normalisation. So within a class, child-bearing and barren instances are observationally
      identical pre-probe -> a matched pair (same features, different hidden outcome) exists for every class
      with 0 < bearing < total. Per-instance distinctness is therefore not a function of pre-decision features.
  (2) CLASS-LEVEL prediction with LEAVE-ONE-FAMILY-OUT CV. Target = worth_probing. Features = PURE pre-decision
      only (label/ctx tokens + sibling_count + route_depth + label shape); rep_bore_child is EXCLUDED (it is a
      probe OUTCOME and is itself lottery-dependent). Methods: B random/majority, C deterministic heuristic,
      D learned logistic regression. Report held-out AUC + accuracy. A model that only memorises app-specific
      label->worth associations shows in-family accuracy but held-out AUC ~ 0.5.
  (3) rep_bore ORACLE check: add rep_bore as a feature to show ALL separating power lives in the (post-decision,
      lottery-dependent) representative outcome -- which the deterministic mechanism already exploits.
"""
from __future__ import annotations

import json
import math
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
random.seed(0)


def load():
    return json.load(open(ROOT / "scratchpad" / "c5" / "dataset.json"))


def tokens(r, with_rep=False):
    t = set()
    for w in (r["label_token"] + " " + r["ctx_token"]).split():
        w = w.strip("{}").lower()
        if w and w != "instance":
            t.add("tok:" + w)
    t.add("sibc:" + ("hi" if r["sibling_count"] >= 20 else "lo"))
    t.add("depth:" + str(r["route_depth"]))
    t.add("words:" + str(r["label_words"]))
    if with_rep:
        t.add("rep:" + ("Y" if r["rep_bore_child"] else "N"))
    return t


def auc(scores, labels):
    pos = [s for s, y in zip(scores, labels) if y]
    neg = [s for s, y in zip(scores, labels) if not y]
    if not pos or not neg:
        return None
    wins = sum((p > n) + 0.5 * (p == n) for p in pos for n in neg)
    return wins / (len(pos) * len(neg))


class Logistic:
    def __init__(self, l2=1.0, epochs=300, lr=0.3):
        self.w = {}
        self.b = 0.0
        self.l2, self.epochs, self.lr = l2, epochs, lr

    def fit(self, X, y):
        for _ in range(self.epochs):
            idx = list(range(len(X)))
            random.shuffle(idx)
            for i in idx:
                z = self.b + sum(self.w.get(f, 0.0) for f in X[i])
                p = 1.0 / (1.0 + math.exp(-max(-30, min(30, z))))
                g = p - y[i]
                self.b -= self.lr * g
                for f in X[i]:
                    self.w[f] = self.w.get(f, 0.0) * (1 - self.lr * self.l2 / max(1, len(X))) - self.lr * g

    def score(self, feats):
        z = self.b + sum(self.w.get(f, 0.0) for f in feats)
        return 1.0 / (1.0 + math.exp(-max(-30, min(30, z))))


def heuristic_C(r):
    # a transparent deterministic semantic/structural heuristic (no hidden labels): prefer classes whose label
    # reads like a content resource with likely per-instance sub-structure. Uses only generic morphology.
    rich = ("record", "doc", "item", "entry", "node", "user", "account", "order", "ticket")
    lab = r["label_token"].split()[0] if r["label_token"] else ""
    return 1.0 if any(lab.startswith(w[:4]) for w in rich) else 0.0


def main():
    rows = load()
    print("=== (1) Instance-level impossibility (matched pairs) ===")
    # for each worth class, bearing<total means a feature-identical barren sibling exists alongside a bearing one
    for r in rows:
        if r["worth_probing"] and r["impossibility_control"]:
            print(f"  {r['fixture']:14s}/{r['label_token'][:14]:14s}: {r['marginal_caps']} bearing of "
                  f"{r['sibling_count']} siblings -> feature-identical bearing & barren instances coexist "
                  f"(label_variance={r['label_variance']}) => per-instance prediction impossible")
    nctrl = sum(r["impossibility_control"] for r in rows)
    print(f"  {nctrl}/{len(rows)} classes are impossibility controls (identical sibling links, barren representative)\n")

    print("=== (2) Class-level worth prediction, LEAVE-ONE-FAMILY-OUT ===")
    fams = sorted({r["family"] for r in rows})
    for with_rep in (False, True):
        tag = "PURE pre-decision" if not with_rep else "+ rep_bore (post-decision oracle-ish)"
        print(f"\n-- features: {tag} --")
        dB, dC, dD = [], [], []
        for holdout in fams:
            tr = [r for r in rows if r["family"] != holdout]
            te = [r for r in rows if r["family"] == holdout]
            ytr = [1 if r["worth_probing"] else 0 for r in tr]
            yte = [1 if r["worth_probing"] else 0 for r in te]
            # B: majority/random
            maj = 1 if sum(ytr) * 2 >= len(ytr) else 0
            sB = [random.random() for _ in te]
            # C: deterministic heuristic
            sC = [heuristic_C(r) for r in te]
            # D: learned logistic on tokens
            m = Logistic()
            m.fit([tokens(r, with_rep) for r in tr], ytr)
            sD = [m.score(tokens(r, with_rep)) for r in te]
            aB, aC, aD = auc(sB, yte), auc(sC, yte), auc(sD, yte)
            accD = sum((s >= 0.5) == bool(y) for s, y in zip(sD, yte)) / max(1, len(yte))
            dB.append(aB); dC.append(aC); dD.append(aD)
            print(f"  holdout={holdout:9s} (n={len(te):2d}, pos={sum(yte)}): "
                  f"AUC  B(rand)={aB} C(heur)={aC} D(learned)={aD}  D_acc={accD:.2f}")
        def mean(xs):
            xs = [x for x in xs if x is not None]
            return round(sum(xs) / len(xs), 3) if xs else None
        print(f"  MEAN held-out AUC: B={mean(dB)} C={mean(dC)} D={mean(dD)}")


if __name__ == "__main__":
    main()
