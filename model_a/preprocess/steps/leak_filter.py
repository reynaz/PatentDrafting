"""
leak_filter.py — sızıntı filtresi (v0, v1). Model KULLANMAZ (K1).

Sürümler (SURUMLER): v0 = istem tekrarı silme + unsur koruması + boşalma koruması.
                     v1 = v0 + terim koruması: bir istem terimi Model A metninden tamamen
                          kaybolacaksa, o terimi içeren ve istemle en az örtüşen silinmiş cümle geri alınır.

patent.json'dan Model A'nın girdisini üretir; istem dilini tekrar eden cümleleri çıkarır.
Kararlar: plan/sizinti-filtresi-kararlar.md (K1–K19).

Girdi (K10): yalnız patent.json — {"id", "model": {...}, "turetilmis": {...}, "bibliyografik": ...}
  Temiz metin (referans etiketleri silinmiş) remove_references()'ın ürettiği "turetilmis"ten okunur (K12).
  Gold set için önce: python run/build_gold_patent_json.py <gold klasörü> <metadata klasörü> <patent_json klasörü>

Çıktılar:
  <cikti>/model_a_input/filter_<sürüm>/<id>.md        Model A girdisi (K14, K11)
  <cikti>/filter_logs/filter_<sürüm>/filter_log.jsonl cümle düzeyi kayıt (K13)
  <cikti>/filter_logs/filter_<sürüm>/filter_report.csv patent düzeyi rapor (K13)

Kullanım:
  python steps/leak_filter.py <patent.json klasörü> <çıktı klasörü> [--version v1 (varsayılan) | v0]
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import statistics
import sys
from pathlib import Path


# ---------------------------------------------------------------------------
# Ayarlar — değişirse filter_version artırılır (K11)
# ---------------------------------------------------------------------------
N = 8                    # n-gram boyu
ESIK = 0.40              # 8-gram örtüşmesi bunu GEÇERSE silinir
KISA_KELIME = 15         # art arda gelen bu sayıdan kısa birimler tek grup değerlendirilir (v0.8)
STEM = 5                 # Türkçe ekler için kaba kök (K15)
MIN_KELIME = 4           # terim sayılacak en kısa kelime (K15)

# Sürüm ayarları. Eski sürümler silinmez, karşılaştırma için çalıştırılabilir kalır (K11).
SURUMLER = {
    "filter_v0": {"terim_korumasi": False},
    "filter_v1": {"terim_korumasi": True},
}

# K3 sınırları (08.12.2026, filtre çalıştırılmadan önce yazıldı)
K3_TERIM_KAPSAMA = 0.95
K3_BAYRAKLI_ORAN = 0.05
K3_KALAN_MEDYAN = 0.08
K3_KALAN_PATENT = 0.30

STOPWORDS = {
    "buluş", "buluşun", "buluşa", "buluşta", "konusu", "ilgili", "olan", "olarak", "olup",
    "şekilde", "sağlayan", "sağlanır", "sağlamak", "edilen", "edilir", "edilmesi", "yapılan",
    "içeren", "içerir", "bulunan", "bulunur", "ilişkin", "ayrıca", "ancak", "şekil", "şekli",
    "özellikle", "tercihen", "herhangi", "birlikte", "arasında", "üzerinde", "içerisinde",
    "sayesinde", "kullanılan", "kullanılır", "mevcut", "teknik", "alanında", "özelliği",
    "karakterize", "bahsedilen", "söz", "şöyle", "bunun", "buna", "böylece", "istem",
    "dolayı", "göre", "kadar", "daha", "veya", "ile", "için", "gibi", "yönelik",
}


# ---------------------------------------------------------------------------
# Metin araçları
# ---------------------------------------------------------------------------
def tr_lower(s: str) -> str:
    return s.replace("I", "ı").replace("İ", "i").lower()


def normalize(metin: str) -> str:
    """Yalnız KARŞILAŞTIRMA için: LaTeX, kalın yazı, tablo işaretleri ve noktalama temizlenir.
    Model A'ya giden metne dokunulmaz."""
    if not metin:
        return ""
    s = re.sub(r"\$\$.*?\$\$", " ", metin, flags=re.S)
    s = re.sub(r"\$[^$]*\$", " ", s)
    s = s.replace("**", " ")
    s = re.sub(r"^\s*\|?[\s:\-|]+\|?\s*$", " ", s, flags=re.M)
    s = s.replace("|", " ")
    s = tr_lower(s)
    s = re.sub(r"[^\wçğıöşü]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def kelimeler(metin: str) -> list[str]:
    return normalize(metin).split()


def ngramlar(kel: list[str], n: int = N) -> set[tuple]:
    return {tuple(kel[i:i + n]) for i in range(len(kel) - n + 1)}


def oran(a: set, b: set) -> float:
    return len(a & b) / len(a) if a else 0.0


def kok(k: str) -> str:
    return k[:STEM]


STOP_KOK = {kok(tr_lower(w)) for w in STOPWORDS}

# Terim sayılmayan istem kalıbı biçimleri (10.12.2026, triaj sonrası dar sürüm).
# TAM kelime eşleşmesi: kök/ek kuralı değil. Gerekçe: "-mesidir", "-arak" eklerini taşıyan fiillerin
# çoğu teknik işlem anlatıyor (kaplanmasıdır, şifrelenerek); yalnız anlamı zayıf fiiller ayıklanır.
YANLIS_ALARM = {
    # yardımcı fiil (etmek / yapmak / olmak)
    "eden", "edilen", "edildiği", "edilmiş", "edip", "ederek", "etmek", "etmeye", "etmesi", "edecek",
    "edebilen", "yapan", "yapılan", "yapılmış", "yaparak", "yapabilen", "yapabilecek", "olması",
    "olmasıdır", "olacak",
    # zayıf fiillerin yüklem / süreklilik biçimleri
    "içermesidir", "yapmasıdır", "oluşmasıdır", "etmesidir", "içermekte", "bulunmakta", "almakta",
    # bağlaç, zaman ve kalıp kelimeleri
    "üzere", "kalan", "almak", "vermek", "rağmen", "sırada", "anda", "önce", "önceki", "elde",
}


def icerik_kelimeleri(kel: list[str]) -> set[str]:
    """K15: 4+ harfli, sık genel kelime olmayan, sayı olmayan kelimeler."""
    return {k for k in kel if len(k) >= MIN_KELIME and not k.isdigit() and kok(k) not in STOP_KOK
            and k not in YANLIS_ALARM}


def kelime_var_mi(k: str, metin_kelimeleri: set[str], kokler: set[str]) -> bool:
    """K15: aynı kök (ilk 5 harf) ya da en fazla 3 harflik ek farkı (mil ~ mile)."""
    if len(k) >= STEM and kok(k) in kokler:
        return True
    return any(
        (len(t) >= 3 and k.startswith(t) and len(k) - len(t) <= 3)
        or (t.startswith(k) and len(t) - len(k) <= 3)
        for t in metin_kelimeleri
    )


def terim_kapsamasi(terimler: set[str], once: list[str], sonra: list[str]) -> tuple[int, int]:
    """Döner: (filtreden önce metinde olan terim sayısı, bunlardan filtreden sonra kalan)."""
    once_set, sonra_set = set(once), set(sonra)
    once_kok = {kok(t) for t in once_set if len(t) >= STEM}
    sonra_kok = {kok(t) for t in sonra_set if len(t) >= STEM}
    vardi = [t for t in terimler if kelime_var_mi(t, once_set, once_kok)]
    kaldi = [t for t in vardi if kelime_var_mi(t, sonra_set, sonra_kok)]
    return len(vardi), len(kaldi)


# ---------------------------------------------------------------------------
# Cümle bölme — birimler orijinal biçimleriyle, ayıraçları korunarak tutulur
# ---------------------------------------------------------------------------
SINIR = re.compile(r"(\n+|(?<=[.!?;])[ \t]+(?=[A-ZÇĞİÖŞÜ0-9\"“'(•\-\$\*]))")


def birimlere_bol(metin: str) -> list[tuple[str, str]]:
    """Metni (birim, ardından gelen ayıraç) çiftlerine böler. ''.join(b+a) == metin."""
    parcalar = SINIR.split(metin)
    cift = []
    for i in range(0, len(parcalar), 2):
        birim = parcalar[i]
        ayirac = parcalar[i + 1] if i + 1 < len(parcalar) else ""
        if birim == "" and cift:
            b, a = cift[-1]
            cift[-1] = (b, a + ayirac)
        else:
            cift.append((birim, ayirac))
    return cift


def grupla(birimler: list[tuple[str, str]]) -> list[list[int]]:
    """Art arda gelen kısa birimler (< KISA_KELIME) tek grup (v0.8 kuralı)."""
    gruplar, kisa = [], []
    for i, (b, _) in enumerate(birimler):
        if not b.strip():
            continue
        if len(kelimeler(b)) < KISA_KELIME:
            kisa.append(i)
            continue
        if kisa:
            gruplar.append(kisa)
            kisa = []
        gruplar.append([i])
    if kisa:
        gruplar.append(kisa)
    return gruplar


# ---------------------------------------------------------------------------
# Girdi okuma
# ---------------------------------------------------------------------------
def patent_oku(yol: Path) -> dict:
    """Yalnız patent.json okur (K10). Temiz metin remove_references()'tan gelir (K12)."""
    d = json.loads(yol.read_text(encoding="utf-8"))
    if "model" not in d or "turetilmis" not in d:
        raise ValueError("patent.json değil (model / turetilmis yok). Gold set için önce "
                         "build_gold_patent_json.py çalıştırın.")
    model, tur, pid = d["model"], d["turetilmis"], d["id"]
    bagimsiz = {i.get("no"): bool(i.get("bagimsiz")) for i in model.get("istemler") or []}
    istemler = [{"no": i["no"], "metin": i["metin_temiz"], "bagimsiz": bagimsiz.get(i["no"], False)}
                for i in tur.get("istemler") or []]
    sema = (model.get("surum") or {}).get("sema_surumu", "")
    return {
        "id": pid,
        "schema_version": sema,
        "baslik": model.get("baslik"),
        "bloklar": [b for b in tur.get("bolumler") or [] if b.get("bolum") != "referans_listesi"],
        "istemler": istemler,
        "parcalar": [r.get("ad", "") for r in model.get("referans_listesi") or [] if r.get("ad")],
    }


# ---------------------------------------------------------------------------
# Filtre
# ---------------------------------------------------------------------------
def parca_deseni(ad: str):
    """Parça adı, kelimeleri Türkçe eklerle geçebilecek şekilde aranır (gövde ~ gövdeye)."""
    k = kelimeler(ad)
    if not k:
        return None
    return re.compile(r"\b" + r"\w*\s+".join(re.escape(w[:STEM] if len(w) > STEM else w) for w in k) + r"\w*")


def surum_adi(s: str) -> str:
    s = s if s.startswith("filter_") else f"filter_{s}"
    if s not in SURUMLER:
        raise ValueError(f"bilinmeyen filtre sürümü {s!r}; mevcut: {sorted(SURUMLER)}")
    return s


def filtrele(p: dict, surum: str) -> tuple[str, list[dict], dict]:
    surum = surum_adi(surum)
    ayar = SURUMLER[surum]
    istem_ng_bagimsiz, istem_ng_bagimli = set(), set()
    for i in p["istemler"]:
        ng = ngramlar(kelimeler(i["metin"]))
        (istem_ng_bagimsiz if i["bagimsiz"] else istem_ng_bagimli).update(ng)
    istem_ng_tum = istem_ng_bagimsiz | istem_ng_bagimli
    istem_ng_bagimli_ozel = istem_ng_bagimli - istem_ng_bagimsiz   # ortak n-gram'lar bağımsız tarafa sayılır

    # 1. Birimler, gruplar, örtüşme
    bloklar = []
    for bi, b in enumerate(p["bloklar"]):
        birimler = birimlere_bol(b.get("metin") or "")
        gruplar = []
        for g in grupla(birimler):
            metin = " ".join(birimler[i][0] for i in g)
            ng = ngramlar(kelimeler(metin))
            o_tum, o_bgs, o_bgl = oran(ng, istem_ng_tum), oran(ng, istem_ng_bagimsiz), oran(ng, istem_ng_bagimli_ozel)
            sil = o_tum > ESIK
            gruplar.append({
                "idx": g, "metin": metin, "o_tum": o_tum, "o_bagimsiz": o_bgs, "o_bagimli": o_bgl,
                "sil": sil, "karar": "silindi" if sil else "kaldi",
                "kaynak": ("bagimsiz" if o_bgs > ESIK else "bagimli") if sil else "",
                "kelime": len(kelimeler(metin)),
            })
        bloklar.append({"sira": bi, "blok": b, "birimler": birimler, "gruplar": gruplar})

    def kalan_metin():
        return " ".join(g["metin"] for bl in bloklar for g in bl["gruplar"] if not g["sil"])

    # 2. Unsur koruması: parça adı Model A metninde yalnız silinen yerde geçiyorsa geri al
    for ad in p["parcalar"]:
        desen = parca_deseni(ad)
        if not desen or desen.search(normalize(kalan_metin())):
            continue
        for bl in bloklar:
            g = next((g for g in bl["gruplar"] if g["sil"] and desen.search(normalize(g["metin"]))), None)
            if g:
                g["sil"], g["karar"] = False, "unsur_korumasi"
                break

    # 2b. Terim koruması (v1): istem terimi Model A metninden tamamen kaybolacaksa, o terimi içeren
    #     ve istemle EN AZ örtüşen silinmiş grup geri alınır. Terim kapsaması ölçüsüyle aynı tanım
    #     kullanılır; bu yüzden v1'de terim kapsaması tanım gereği ~%100 olur ve başarı ölçüsü
    #     DEĞİLDİR — v1'in bedeli sızıntı ölçüleriyle (kalan istem ifadesi) değerlendirilir.
    terim_korunan_grup = 0
    if ayar["terim_korumasi"]:
        terimler = icerik_kelimeleri([k for i in p["istemler"] for k in kelimeler(i["metin"])])
        tum = set(kelimeler(" ".join(g["metin"] for bl in bloklar for g in bl["gruplar"])))
        tum_kok = {kok(t) for t in tum if len(t) >= STEM}
        for t in sorted(t for t in terimler if kelime_var_mi(t, tum, tum_kok)):
            kalan = set(kelimeler(kalan_metin()))
            if kelime_var_mi(t, kalan, {kok(x) for x in kalan if len(x) >= STEM}):
                continue
            adaylar = []
            for bl in bloklar:
                for g in bl["gruplar"]:
                    if g["sil"]:
                        gk = set(kelimeler(g["metin"]))
                        if kelime_var_mi(t, gk, {kok(x) for x in gk if len(x) >= STEM}):
                            adaylar.append((g["o_tum"], bl["sira"], g["idx"][0], g))
            if adaylar:
                g = min(adaylar, key=lambda x: x[:3])[3]
                g["sil"], g["karar"] = False, "terim_korumasi"
                terim_korunan_grup += 1

    # 3. Boşalma koruması (K4): bölüm tamamen boşalacaksa en az örtüşen grup kalır
    bosalma = 0
    for bl in bloklar:
        dolu = [g for g in bl["gruplar"]]
        if dolu and all(g["sil"] for g in dolu):
            g = min(dolu, key=lambda x: x["o_tum"])
            g["sil"], g["karar"] = False, "bosalma_korumasi"
            bosalma += 1

    # 4. Markdown (K9: yalnız baslik + blok baslik + metin; iç bölüm etiketi yazılmaz)
    parcalar_md = []
    if p["baslik"]:
        parcalar_md.append(p["baslik"].strip())
    for bl in bloklar:
        silinecek = {i for g in bl["gruplar"] if g["sil"] for i in g["idx"]}
        metin = "".join(b + a for i, (b, a) in enumerate(bl["birimler"]) if i not in silinecek)
        metin = re.sub(r"\n{3,}", "\n\n", metin).strip()
        baslik = (bl["blok"].get("baslik") or "").strip()
        parca = "\n\n".join(x for x in (baslik, metin) if x)
        if parca:
            parcalar_md.append(parca)
    md = "\n\n".join(parcalar_md) + "\n"

    # 5. Ölçüler (K2, K3)
    once_kel = kelimeler(" ".join(g["metin"] for bl in bloklar for g in bl["gruplar"]))
    sonra_kel = kelimeler(kalan_metin())
    bos_bolum = sum(1 for bl in bloklar if bl["gruplar"] and all(g["sil"] for g in bl["gruplar"]))
    once_norm, sonra_norm = " ".join(once_kel), " ".join(sonra_kel)
    unsur_kaybi = 0
    for ad in p["parcalar"]:
        desen = parca_deseni(ad)
        if desen and desen.search(once_norm) and not desen.search(sonra_norm):
            unsur_kaybi += 1
    terimler = icerik_kelimeleri([k for i in p["istemler"] for k in kelimeler(i["metin"])])
    vardi, kaldi = terim_kapsamasi(terimler, once_kel, sonra_kel)
    kapsama = kaldi / vardi if vardi else 1.0
    kalan_once = oran(ngramlar(once_kel), istem_ng_tum)
    kalan_sonra = oran(ngramlar(sonra_kel), istem_ng_tum)
    # İstem tarafından bakış (12.12.2026): bağımsız istemin 8-gram'larının yüzde kaçı Model A metninde aynen duruyor.
    # kalan_istem_ifadesi md'nin ne kadarının istem olduğunu ölçer; md uzunsa istemin tamamı içinde olsa bile düşük çıkar.
    sonra_ng = ngramlar(sonra_kel)
    bagimsiz_kalan = max((oran(ngramlar(kelimeler(i["metin"])), sonra_ng) for i in p["istemler"] if i["bagimsiz"]),
                         default=0.0)
    silinen_kel = sum(g["kelime"] for bl in bloklar for g in bl["gruplar"] if g["sil"])
    toplam_kel = sum(g["kelime"] for bl in bloklar for g in bl["gruplar"]) or 1
    silinen_bagimli = sum(g["kelime"] for bl in bloklar for g in bl["gruplar"] if g["sil"] and g["kaynak"] == "bagimli")

    rapor = {
        "id": p["id"],
        "bos_bolum": bos_bolum,
        "unsur_kaybi": unsur_kaybi,
        "terim_kapsamasi": round(kapsama, 4),
        "terim_once": vardi,
        "terim_sonra": kaldi,
        "kalan_istem_ifadesi_once": round(kalan_once, 4),
        "kalan_istem_ifadesi": round(kalan_sonra, 4),
        "bagimsiz_istemin_mdde_kalan_orani": round(bagimsiz_kalan, 4),
        "cikarilan_metin_orani": round(silinen_kel / toplam_kel, 4),
        "silinen_kelime": silinen_kel,
        "silinen_kelime_bagimli_kaynakli": silinen_bagimli,
        "bosalma_korumasi": bosalma,
        "terim_korumasi": terim_korunan_grup,
        "bayrak_terim_kapsamasi": int(kapsama < K3_TERIM_KAPSAMA),
        "bayrak_kalan_istem": int(kalan_sonra > K3_KALAN_PATENT),
        "filter_version": surum,
        "schema_version": p["schema_version"],
    }

    kayit = []
    for bl in bloklar:
        for g in bl["gruplar"]:
            if g["karar"] == "kaldi":
                continue
            kayit.append({
                "id": p["id"], "blok_sira": bl["sira"], "bolum": bl["blok"].get("bolum"),
                "metin": g["metin"], "ortusme": round(g["o_tum"], 4),
                "ortusme_bagimsiz": round(g["o_bagimsiz"], 4), "ortusme_bagimli": round(g["o_bagimli"], 4),
                "kaynak": g["kaynak"], "karar": g["karar"], "filter_version": surum,
            })
    return md, kayit, rapor


# ---------------------------------------------------------------------------
# Toplu çalıştırma ve K3 / K5 özeti
# ---------------------------------------------------------------------------
def ozet_yaz(raporlar: list[dict]) -> None:
    n = len(raporlar)
    bayrakli = [r for r in raporlar if r["bayrak_terim_kapsamasi"]]
    kalan = [r["kalan_istem_ifadesi"] for r in raporlar]
    print(f"\nİşlenen patent: {n}")
    print("\nK3 kabul sınırları")
    def satir(ad, deger, gecti):
        print(f"  [{'GEÇTİ' if gecti else 'KALDI'}] {ad}: {deger}")
    satir("Boşalan bölüm (toplam, sınır 0)", sum(r["bos_bolum"] for r in raporlar),
          sum(r["bos_bolum"] for r in raporlar) == 0)
    satir("Unsur kaybı (toplam, sınır 0)", sum(r["unsur_kaybi"] for r in raporlar),
          sum(r["unsur_kaybi"] for r in raporlar) == 0)
    satir(f"Terim kapsaması < %95 olan patent (sınır ≤ %5)",
          f"{len(bayrakli)}/{n} = %{100 * len(bayrakli) / n:.1f}", len(bayrakli) / n <= K3_BAYRAKLI_ORAN)
    satir("Kalan istem ifadesi medyanı (sınır ≤ %8)", f"%{100 * statistics.median(kalan):.1f}",
          statistics.median(kalan) <= K3_KALAN_MEDYAN)
    print(f"  [bilgi] Kalan istem ifadesi > %30 olan (bayrak): {sum(r['bayrak_kalan_istem'] for r in raporlar)}")
    bk = [r["bagimsiz_istemin_mdde_kalan_orani"] for r in raporlar]
    print(f"  [bilgi] Bağımsız istemin md'de aynen kalan oranı: medyan %{100 * statistics.median(bk):.1f}, "
          f"yarısından fazlası md'de kalan patent: {sum(1 for x in bk if x >= 0.5)}/{n}")
    print(f"  [bilgi] Kalan istem ifadesi filtreden ÖNCE medyan: "
          f"%{100 * statistics.median(r['kalan_istem_ifadesi_once'] for r in raporlar):.1f}")
    print(f"  [bilgi] Çıkarılan metin medyan: %{100 * statistics.median(r['cikarilan_metin_orani'] for r in raporlar):.1f}")
    print(f"  [bilgi] Boşalma koruması devreye giren blok: {sum(r['bosalma_korumasi'] for r in raporlar)}")
    tk = sum(r.get("terim_korumasi", 0) for r in raporlar)
    if tk:
        print(f"  [bilgi] Terim koruması ile geri alınan grup: {tk} "
              f"({sum(1 for r in raporlar if r.get('terim_korumasi'))} patentte)")
        print("  [UYARI] Bu sürümde terim kapsaması tanım gereği yüksek çıkar; başarı ölçüsü değildir. "
              "Bedel kalan istem ifadesine bakılarak değerlendirilir.")

    print("\nK5 — bağımlı istemler için gevşek eşik")
    if len(bayrakli) / n <= K3_BAYRAKLI_ORAN:
        print("  1. soru: filtre çok bilgi siliyor mu? HAYIR -> gevşek eşik eklenmez.")
    else:
        sil = sum(r["silinen_kelime"] for r in bayrakli) or 1
        bgl = sum(r["silinen_kelime_bagimli_kaynakli"] for r in bayrakli)
        print(f"  1. soru: EVET. 2. soru: bayraklı patentlerde silinen metnin %{100 * bgl / sil:.0f}'i bağımlı kaynaklı "
              f"-> {'gevşek eşik denenir' if bgl / sil > 0.5 else 'gevşek eşik çözmez, başka çözüm aranır'}.")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("girdi")
    ap.add_argument("cikti")
    ap.add_argument("--version", default="v1")  # 10.12.2026: v1 kabul edildi
    a = ap.parse_args()
    surum = surum_adi(a.version)
    girdi, cikti = Path(a.girdi), Path(a.cikti)
    md_klasor = cikti / "model_a_input" / surum
    log_klasor = cikti / "filter_logs" / surum
    md_klasor.mkdir(parents=True, exist_ok=True)
    log_klasor.mkdir(parents=True, exist_ok=True)

    raporlar, hatalar = [], []
    with open(log_klasor / "filter_log.jsonl", "w", encoding="utf-8") as logf:
        for yol in sorted(girdi.rglob("patent.json")):
            try:
                p = patent_oku(yol)
                md, kayit, rapor = filtrele(p, surum)
            except Exception as e:
                hatalar.append((str(yol), f"{type(e).__name__}: {e}"))
                continue
            (md_klasor / f"{p['id']}.md").write_text(md, encoding="utf-8")
            for k in kayit:
                logf.write(json.dumps(k, ensure_ascii=False) + "\n")
            raporlar.append(rapor)

    if raporlar:
        with open(log_klasor / "filter_report.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(raporlar[0].keys()))
            w.writeheader()
            w.writerows(raporlar)
        ozet_yaz(raporlar)
    for y, h in hatalar:
        print(f"  HATA (atlandı): {y} — {h}")
    print(f"\nÇıktılar: {md_klasor}/  ·  {log_klasor}/")
    sys.exit(1 if not raporlar else 0)


if __name__ == "__main__":
    main()
