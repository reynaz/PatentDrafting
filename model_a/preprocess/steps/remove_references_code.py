"""
remove_references_code.py — ModelCikti'den türetilmiş alanları hesaplar. Model KULLANMAZ.

İki iş:
  1. Referans etiketlerini ham metinden silmek (temiz özet / tarifname / istemler).
  2. Bayrak koymak: "[okunamadı]" işareti varsa (A10), buluş adı yoksa (F1).
  - Hangi parantezin referans olduğu kararı modelin referans_listesi'nden gelir.
  - Kod yalnız silme işini yapar; metnin geri kalanına dokunmaz.

Silme kuralları (v0.28 davranışı korunarak):
  Silinir : (1) (12) (2.4.1) (7.10) (1a) (230-L)        sayısal etiketler, listede olmasa da
            (3, 4) (3 ve 4) (2a-2c) (2a‐2c) (2a–2c)       çoklu / aralık — her parça etiketse, tire çeşidi fark etmez (A7)
            (F) (A) (f)                                    harf etiketleri — YALNIZ listede varsa
  Korunur : (20 °C) (%5) (Ø50 mm) (örneğin 100 ms)        birim / değer / örnek
            (I) (IV)                                       Romen rakamı — listede yoksa
            (2019)                                         yıl — listede yoksa
"""
from __future__ import annotations

import re
from typing import Iterable, Set, Tuple

from patent_schema import ModelCikti, TemizBlok, TemizIstem, Turetilmis

# A7: metindeki tire olduğu gibi kalır; kod bütün tire çeşitlerini tanır
# - (U+002D)  ‐ (U+2010)  ‑ (U+2011)  ‒ (U+2012)  – (U+2013)  — (U+2014)  ― (U+2015)  − (U+2212)
TIRE = "\\-\u2010\u2011\u2012\u2013\u2014\u2015\u2212"

# Sayısal etiket: 2, 2.4.1, 1a, 230-L, 2.1b
SAYISAL = re.compile(rf"\d+(?:\.\d+)*[a-zçğıöşü]?(?:[{TIRE}][A-ZÇĞİÖŞÜ]+)?")
YIL = re.compile(r"(?:19|20)\d{2}")
ROMEN = re.compile(r"[IVXLCDM]+")
TEK_HARF = re.compile(r"[A-Za-zÇĞİÖŞÜçğıöşü]")
PARANTEZ = re.compile(r"\s*\(([^()]{1,40})\)")
AYRAC = re.compile(r"\s*(?:,|\bve\b)\s*")
ARALIK = re.compile(rf"\s*[{TIRE}]\s*")
OKUNAMADI = "[okunamadı]"


def _liste_kumesi(no_listesi: Iterable[str]) -> Set[str]:
    return {n.strip() for n in no_listesi if n and n.strip()}


def _tek_etiket_mi(parca: str, liste: Set[str]) -> bool:
    if parca in liste:
        return True
    if TEK_HARF.fullmatch(parca):                     # (f) -> listede (F) varsa
        return parca.upper() in liste or parca.lower() in liste
    if YIL.fullmatch(parca) or ROMEN.fullmatch(parca):
        return False                                   # listede değilse korunur
    return bool(SAYISAL.fullmatch(parca))


def etiket_mi(icerik: str, liste: Set[str]) -> bool:
    """Parantez içeriği bütünüyle referans etiketi(leri)nden mi oluşuyor?"""
    icerik = icerik.strip()
    if not icerik:
        return False
    for parca in AYRAC.split(icerik):
        parca = parca.strip()
        if not parca:
            return False
        if _tek_etiket_mi(parca, liste):
            continue
        uclar = ARALIK.split(parca)                    # 2a-2c
        if len(uclar) == 2 and all(_tek_etiket_mi(u, liste) for u in uclar):
            continue
        return False
    return True


def referans_sil(metin: str, liste: Set[str]) -> Tuple[str, int]:
    """Etiket olan parantezleri (önündeki boşlukla birlikte) siler. Döner: (temiz, silinen_sayisi)."""
    sayac = 0

    def degistir(m: re.Match) -> str:
        nonlocal sayac
        if etiket_mi(m.group(1), liste):
            sayac += 1
            return ""
        return m.group(0)

    return PARANTEZ.sub(degistir, metin), sayac


def turet(cikti: ModelCikti) -> Turetilmis:
    liste = _liste_kumesi(r.no for r in cikti.referans_listesi)
    toplam = 0

    ozet, n = referans_sil(cikti.ozet_ham.metin, liste)
    toplam += n

    bolumler = []
    for blok in cikti.tarifname:
        if blok.bolum == "referans_listesi":           # temiz sürüme girmez (v0.28 ile aynı)
            continue
        temiz, n = referans_sil(blok.metin, liste)
        toplam += n
        bolumler.append(TemizBlok(bolum=blok.bolum, baslik=blok.baslik, metin=temiz))

    istemler = []
    for istem in cikti.istemler:
        temiz, n = referans_sil(istem.metin, liste)
        toplam += n
        istemler.append(TemizIstem(no=istem.no, metin_temiz=temiz))

    bayraklar = []
    tum_metin = [cikti.ozet_ham.metin] + [b.metin for b in cikti.tarifname] + [i.metin for i in cikti.istemler]
    if any(OKUNAMADI in m for m in tum_metin):          # A10
        bayraklar.append("okunamadi_var")
    if not cikti.baslik:                                  # F1
        bayraklar.append("baslik_yok")

    return Turetilmis(ozet=ozet, bolumler=bolumler, istemler=istemler,
                      silinen_etiket_sayisi=toplam, bayraklar=bayraklar)
