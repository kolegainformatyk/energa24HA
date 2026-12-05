# Energa 24 - faktury dla Home Assistant

Nieoficjalna integracja Home Assistant, która pobiera z portalu [24.energa.pl](https://24.energa.pl) saldo konta i faktury za prąd. Dzięki niej w HA widać prawdziwe koszty z faktur, a nie tylko szacunek „zużycie × cena”.

**Zużycie (kWh) jest odczytywane z faktur PDF.** Energa nie udostępnia zużycia w danych portalu (lista faktur zawiera tylko kwoty i daty), więc integracja sama pobiera PDF każdej faktury i odczytuje z niego okres rozliczeniowy i kWh - szczegóły w sekcji [Zużycie z faktur](#zużycie-z-faktur).

> Integracja nie jest powiązana z Energa ani Grupą Orlen. Korzysta z nieoficjalnego API portalu, więc może przestać działać po zmianach po stronie Energi.

![Panel Energa 24 w Home Assistant](docs/panel.png)

## Panel z wykresem

Integracja dodaje w menu bocznym Home Assistant panel **Energa 24** (bez konfigurowania kart):

- saldo, najbliższa płatność (na czerwono po terminie) i suma faktur w bieżącym roku,
- koszt prądu za każdy miesiąc z kwotą nad słupkiem, domyślnie ostatnie 24 miesiące,
- przełącznik lat z sumą zł i kWh za każdy rok całej historii konta,
- po dotknięciu miesiąca: koszt, zużycie w kWh i średnia cena za kWh,
- przycisk **Pobierz całą historię**.

![Wybrany rok i miesiąc](docs/panel-rok.png)

Zrzuty pokazują przykładowe dane.

## Co daje

Dla każdego konta w Energa 24 powstają czujniki:

| Czujnik | Wartość |
|---|---|
| Energa saldo | saldo konta w zł (znaczenie znaku w atrybucie) |
| Energa ostatnia faktura | kwota brutto ostatniej faktury; atrybuty: numer, data wystawienia, termin płatności, okres, czy zapłacona |
| Energa najbliższa płatność | termin najstarszej niezapłaconej faktury |
| Energa faktury | liczba faktur z 24 miesięcy; atrybut `faktury` z listą (numer, data, okres, kwota, zapłacona) |
| Energa koszt w tym roku | suma faktur wystawionych w bieżącym roku (noty odsetkowe osobno w atrybucie) |
| Energa noty odsetkowe | suma niezapłaconych not odsetkowych; atrybut z listą not |
| Energa zużycie z faktur | kWh z ostatnich 12 miesięcy; atrybut `miesiace` z kWh i kosztem za każdy miesiąc całej historii |

Faktury i noty odsetkowe są rozdzielane - „ostatnia faktura” nie pokaże noty za kilka złotych.

Saldo i najnowsze dokumenty odświeżają się co 6 godzin, a pełna historia (wszystko, co udostępnia portal) raz na dobę.

## Zużycie z faktur

Energa nie udostępnia zużycia w kWh przez portal ani jego API: lista faktur zawiera tylko numer, daty, kwotę i status płatności. Zużycie jest wyłącznie w treści faktury PDF (okres rozliczeniowy i kWh). Integracja raz pobiera PDF każdej faktury, odczytuje z niego okres i kWh (wbudowanym czytnikiem, bez dodatkowych bibliotek) i rozdziela je na miesiące proporcjonalnie do dni. Pliki PDF zostają lokalnie w `/config/energa24/faktury/`.

Usługa `energa24.pobierz_faktury` pobiera na żądanie wszystkie brakujące PDF do tego katalogu.

Pełna historia pobiera się sama raz na dobę. Żeby pobrać ją od razu (np. zaraz po instalacji), użyj przycisku **Pobierz całą historię** w panelu Energa 24, przycisku na stronie urządzenia konta albo usługi `energa24.pobierz_historie`.

## Wykres kosztów

Integracja zapisuje miesięczne kwoty faktur i not do statystyk długoterminowych Home Assistant:

- `energa24:faktury_<numer konta>`
- `energa24:noty_<numer konta>`
- `energa24:zuzycie_<numer konta>` - kWh z faktur wg miesiąca zużycia
- `energa24:koszt_<numer konta>` - koszt z faktur wg miesiąca zużycia

Miesiące, które zniknęły już z portalu, zostają w archiwum integracji, więc wykres nie traci starszej historii.

Aby zobaczyć wykres: dodaj do dashboardu kartę **Wykres statystyk** (statistics graph), wybierz statystykę `Energa faktury …`, okres **Miesiąc**, typ **Zmiana**, wykres **słupkowy**.

## Instalacja

### Przez HACS (zalecane)

1. HACS → menu ⋮ → **Niestandardowe repozytoria**.
2. Wklej `https://github.com/kolegainformatyk/energa24HA`, typ **Integracja**, dodaj.
3. Znajdź **Energa 24 - faktury** i kliknij **Pobierz**.
4. Zrestartuj Home Assistant.

### Ręcznie

1. Skopiuj katalog `custom_components/energa24` do `/config/custom_components/energa24` w Home Assistant.
2. Zrestartuj Home Assistant.

## Konfiguracja

1. **Ustawienia → Urządzenia i usługi → Dodaj integrację → Energa 24**.
2. Wpisz login i hasło do portalu 24.energa.pl. Jeśli logujesz się kontem Orlen (OrlenID), zaznacz **Konto OrlenID**.
3. Po zatwierdzeniu czujniki pojawią się w ciągu kilkunastu sekund.

Gdy hasło przestanie działać, HA sam poprosi o nowe.

## Bezpieczeństwo i prywatność

- Login i hasło są przechowywane wyłącznie w konfiguracji Home Assistant i wysyłane tylko do `24.energa.pl` (oraz `oid-ws.orlen.pl` przy logowaniu OrlenID). Integracja ma wbudowaną blokadę, która nie wyśle ich na żaden inny adres.
- Tokeny sesji są trzymane tylko w pamięci.
- Brak telemetrii; integracja nie pobiera niczego z internetu poza portalem Energi.

## Podziękowania

Komunikacja z portalem opiera się na bibliotece [energa24-api](https://github.com/vincentto13/energa24-api) autorstwa Pawła Rapkiewicza (licencja MIT), dołączonej w katalogu `vendor_energa` z drobnymi poprawkami bezpieczeństwa.

## Licencja

MIT
