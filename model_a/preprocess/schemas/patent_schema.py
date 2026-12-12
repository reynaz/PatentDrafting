"""
patent.json şeması — model tabanlı preprocess (taslak, sema_surumu 0.3)

Üç kaynak, üç alt nesne:
  model       -> ModelCikti   : preprocess modelinin PDF'ten ürettiği her şey (tek kaynak = ham metin)
  turetilmis  -> Turetilmis   : remove_references_code.py'nin ModelCikti'den kodla hesapladığı alanlar
  bibliyografik -> Bibliyografik: metadata/<id>.json (Metadata sınıfı) + check_metadata() sonuçları;
                                  modele hiç verilmez (K20, K21)

Ekip kararları (30.11.2026):
  - eksik_bolumler, bagimsiz_istemler kaldırıldı
  - tarifname sıralı liste; her blokta baslik ve sayfalar var
  - bulus_turu ve metin_ici_akademik_atif şemada kalır
  - bagimlilik_turu: None / "sayili" / "onceki_tum"

Annotation guideline kararları (03.12.2026) — şemaya yansıyanlar:
  - C6: istem kendisinden sonraki / olmayan bir isteme atıf yapıyorsa çıktı REDDEDİLİR
  - D1: referans numarasının sonundaki nokta atılır ("2.1." -> "2.1")
  - E1: şekil numarası "Şekil" kelimesi olmadan yazılır ("4.1", "1-a")
  - F1: buluş adı bulunamazsa baslik = None (bayrağı remove_references_code.py koyar)
  - A10 / F1: bayraklar Turetilmis.bayraklar alanına kodla yazılır, model yazmaz

Guideline kararı (04.12.2026) — şemaya yansıyan:
  - B11: kök başlık tablosunda olmayan bölüm başlığı -> bolum = "diger", baslik aynen korunur
"""
from __future__ import annotations

import re
from typing import List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

SEMA_SURUMU = "0.3"

SayfaTuru = Literal["ozet", "istemler", "tarifname", "sekil", "bos", "taranmis"]
BolumAdi = Literal[
    "teknik_alan",
    "onceki_teknik",
    "amac",
    "sekil_aciklamalari",
    "referans_listesi",
    "detayli_aciklama",
    "govde",  # ilk başlıktan önce gelen / hiçbir başlık altında olmayan metin
    "diger",  # B11: kök başlık tablosunda olmayan bölüm başlığı; başlık baslik alanında aynen durur
]


class Sema(BaseModel):
    # Şemada olmayan alan gelirse hata ver: model alan uyduramasın
    model_config = ConfigDict(extra="forbid")


# --------------------------------------------------------------------------- #
# 1. MODEL ÇIKTISI
# --------------------------------------------------------------------------- #
class Surum(Sema):
    model_surumu: str          # ör. ağırlık adı + hash
    prompt_surumu: str
    sema_surumu: str = SEMA_SURUMU


class Ozet(Sema):
    metin: str                 # HAM, verbatim (referans numaraları dahil)
    sayfalar: List[int] = Field(default_factory=list)   # provenance


class Istem(Sema):
    no: int
    metin: str                 # HAM, verbatim — Model B hedefi
    bagimsiz: bool
    bagli_oldugu: Optional[List[int]] = None            # bağımsızsa None
    bagimlilik_turu: Optional[Literal["sayili", "onceki_tum"]] = None
    # Ekip kararı 30.11.2026:
    #   None         -> bağlı olduğu istem yok (bağımsız istem)
    #   "sayili"     -> bir veya birden fazla isteme bağlı, ama kendisinden önceki istemlerin tamamı değil
    #   "onceki_tum" -> kendisinden önceki istemlerin tamamına bağlı: bagli_oldugu == [1 … no-1]
    sayfalar: List[int] = Field(default_factory=list)

    @model_validator(mode="after")
    def _bagimlilik_tutarliligi(self):
        # Aynı bilgi üç alanda duruyor; birbirini yalanlamasın (bagimsiz_ama_atifli dersi)
        if self.bagimsiz:
            if self.bagli_oldugu or self.bagimlilik_turu is not None:
                raise ValueError(f"istem {self.no}: bağımsız ama bagli_oldugu/bagimlilik_turu dolu")
            return self
        if not self.bagli_oldugu:
            raise ValueError(f"istem {self.no}: bağımlı ama bagli_oldugu boş")
        # Ekip kararı 10.12.2026: kendisine ya da sonraki bir isteme atıf PDF'te gerçekten öyle
        # yazılmış olabilir (ör. 2025_008561 istem 4 -> [4]); metin verbatim alındığı için hata sayılmaz.
        # Yalnız 1'den küçük numara geçersizdir.
        if any(n < 1 for n in self.bagli_oldugu):
            raise ValueError(f"istem {self.no}: geçersiz istem numarasına atıf {self.bagli_oldugu}")
        beklenen = "onceki_tum" if sorted(set(self.bagli_oldugu)) == list(range(1, self.no)) else "sayili"
        if self.bagimlilik_turu != beklenen:
            raise ValueError(f"istem {self.no}: bagimlilik_turu {self.bagimlilik_turu!r}, beklenen {beklenen!r}")
        return self


class TarifnameBlogu(Sema):
    bolum: BolumAdi
    baslik: Optional[str] = None   # PDF'teki başlık metni aynen; başlıksız blokta None
    metin: str                     # HAM, verbatim — Model B hedefi
    sayfalar: List[int] = Field(default_factory=list)


class ReferansMaddesi(Sema):
    no: str                    # "2.4.1", "1a", "E" — string, sayı değil; sondaki nokta YOK (D1)
    ad: str                    # yalnız parça adı; yanındaki açıklama girmez (D3)

    @model_validator(mode="after")
    def _no_bicimi(self):
        if not self.no.strip() or self.no.strip().endswith("."):
            raise ValueError(f"referans no {self.no!r}: boş ya da sonunda nokta var (D1)")
        return self


class Sekil(Sema):
    no: str                    # "1", "4.1", "1-a" — "Şekil" kelimesi YOK, PDF'teki yazım (E1)
    aciklama: Optional[str] = None   # şekil açıklamaları bölümündeki cümle; yoksa None (E2)
    sayfa: Optional[int] = None      # şeklin çizildiği sayfa; çizim yoksa None (E2)
    dosya: Optional[str] = None      # images/sayfa_N.png — pipeline yazar, model değil

    @model_validator(mode="after")
    def _no_bicimi(self):
        if not self.no.strip() or self.no.strip().lower().startswith(("şekil", "sekil", "şeki̇l")):
            raise ValueError(f"şekil no {self.no!r}: boş ya da 'Şekil' kelimesi içeriyor (E1)")
        return self


class ModelCikti(Sema):
    surum: Surum
    sayfa_turleri: List[SayfaTuru]
    baslik: Optional[str]                    # tarifname başındaki buluş adı, aynen; yoksa None (F1)
    ozet_ham: Ozet
    istemler: List[Istem]
    tarifname: List[TarifnameBlogu]          # SIRALI liste: belgedeki gerçek sıra
    referans_listesi: List[ReferansMaddesi] = Field(default_factory=list)
    sekiller: List[Sekil] = Field(default_factory=list)
    atif_listesi: List[str] = Field(default_factory=list)   # önceki teknikteki patent/yayın numaraları
    kaynakca: Optional[List[str]] = None     # Ne Model A'ya ne Model B hedefine girer

    # Ekip kararı 30.11.2026: iki alan da şemada kalır
    bulus_turu: Optional[List[Literal["cihaz", "yontem", "bilesim", "kullanim"]]] = None
    metin_ici_akademik_atif: Optional[List[str]] = None


# --------------------------------------------------------------------------- #
# 2. TÜRETİLMİŞ ALANLAR (remove_references_code.py üretir, model değil)
# --------------------------------------------------------------------------- #
class TemizBlok(Sema):
    bolum: BolumAdi
    baslik: Optional[str] = None
    metin: str                 # referans etiketleri silinmiş


class TemizIstem(Sema):
    no: int
    metin_temiz: str


class Turetilmis(Sema):
    ozet: str                          # ozet_ham - referans etiketleri
    bolumler: List[TemizBlok]          # tarifname - referans etiketleri - referans_listesi blokları
    istemler: List[TemizIstem]
    silinen_etiket_sayisi: int         # denetim için: kaç etiket silindi
    bayraklar: List[Literal["okunamadi_var", "baslik_yok", "tarifname_kisa"]] = Field(default_factory=list)
    # okunamadi_var: metinde "[okunamadı]" işareti var (A10) -> Model B eğitiminden çıkarılması önerilir
    # baslik_yok   : buluş adı bulunamadı (F1)
    # tarifname_kisa: tarifname 1500 karakterden kısa (K28; validate_output() koyar, merge_metadata() ekler)


# --------------------------------------------------------------------------- #
# 3. META (modele verilmez)
#
#   metadata/<id>.json  -> Metadata      : TÜRKPATENT ne diyor (yalnız ham bilgi)        — K20
#   patent.json         -> Bibliyografik : Metadata + check_metadata()'nın hesapladıkları — K21
#
# Kişisel veri (buluşçu, başvuru sahibi, vekil) için alan YOK; extra="forbid" olduğu için
# metadata.json'a böyle bir alan yazılırsa doğrulama hata verir (veri minimizasyonu, 24.10 kuralı).
# --------------------------------------------------------------------------- #
TARIH = r"^\d{4}-\d{2}-\d{2}$"                 # YYYY-AA-GG


class Metadata(Sema):
    """metadata/<id>.json — pipeline'ın okuduğu tek metadata dosyası. Hesaplanan alan içermez."""
    basvuru_no: str = Field(pattern=r"^\d{4}/\d{6}$")          # TÜRKPATENT'teki gibi: 2026/004403
    # Dosya adı ve patent.json id'si "/" yerine "_" kullanır (metadata/2026_004403.json);
    # merge_metadata() basvuru_no.replace("/", "_") == id olduğunu kontrol eder.
    alan: str = Field(pattern=r"^[A-H]\d{2}$")                 # patentin seçildiği sınıf: A47, A61, B60, G06, H01
    basvuru_tarihi: Optional[str] = Field(default=None, pattern=TARIH)
    ruchan_tarihleri: List[str] = Field(default_factory=list)  # her biri YYYY-AA-GG; rüçhan yoksa []
    ruchan_ulke: Optional[str] = None                          # ülke kodu (TR, US …); rüçhan yoksa None
    ipc: List[str] = Field(default_factory=list)               # TÜRKPATENT'teki IPC sınıfları, aynen
    basvuru_dili: Optional[str] = None                         # TUR, ENG, DEU …
    pct_basvuru_no: Optional[str] = None                       # yoksa None
    epc_basvuru_no: Optional[str] = None                       # yoksa None
    tescil_tarihi: Optional[str] = Field(default=None, pattern=TARIH)
    tescil_yayin_no: Optional[str] = None                      # B yayın numarası
    arastirma_raporu_yayin_no: Optional[str] = None            # A3 yayın numarası
    kaynak: Literal["detay_json", "biblio.csv"]                # metadata nereden dolduruldu

    @model_validator(mode="after")
    def _ruchan_bicimi(self):
        hatali = [t for t in self.ruchan_tarihleri if not re.fullmatch(TARIH, t)]
        if hatali:
            raise ValueError(f"rüçhan tarihi YYYY-AA-GG değil: {hatali}")
        if self.ruchan_tarihleri and not self.ruchan_ulke:
            raise ValueError("rüçhan tarihi var ama ruchan_ulke boş")
        return self


class Bibliyografik(Metadata):
    """patent.json içindeki metadata: Metadata'nın alanları + check_metadata()'nın hesapladıkları (K21)."""
    kesim_tarihi: Optional[str] = Field(default=None, pattern=TARIH)   # en erken rüçhan, yoksa başvuru tarihi
    yabanci_ruchan: bool = False                                       # ruchan_ulke TR değil
    yabanci_koken: bool = False
    yabanci_koken_neden: List[str] = Field(default_factory=list)


# --------------------------------------------------------------------------- #
# 4. SON patent.json
# --------------------------------------------------------------------------- #
class PatentJson(Sema):
    id: str                    # dosya adından — modelden ASLA okunmaz
    kaynak_pdf: str
    belge_turu: Literal["tescilli_patent"] = "tescilli_patent"
    bibliyografik: Optional[Bibliyografik] = None   # meta dosyası yoksa None + bayrak
    model: ModelCikti
    turetilmis: Turetilmis


if __name__ == "__main__":
    # Modelin constrained decoding'de kullanacağı JSON Schema'yı yazdır
    import json
    print(json.dumps(ModelCikti.model_json_schema(), ensure_ascii=False, indent=2))
