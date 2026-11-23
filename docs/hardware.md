Werking van het circuit (Blokschema & Uitleg):

Voedingsingang & Beveiliging: Hoe de parallelle DC Barrel Jack (max. 5A) en schroefterminal (12A) werken, inclusief de werking van de P-MOSFET ompoolbeveiliging (SI4435FDY), de rode fout-LED (D4 + 1N4148), de hoofdschakelaar (SW3) en de resettable PTC polyfuses (F1–F5).

Spanningsconversie: Uitleg over de MP2338 buck converter (5V voor de microcontroller) en de L78L05 LDO (5V voor VCC2 van de isolator).

Galvanische scheiding & Level-shifting: Uitleg over hoe de TI ISO6440DWR de PC/USB-kant (GND1) 100% scheidt van de LED-voedingskant (GND2) en het 3.3V signaal omzet naar 5V data.

USB-C & Voedingskeuze: Expliciete waarschuwing dat VBUS (5V) vanuit USB bewust is weggelaten om terugstroom naar de PC te voorkomen, en dat de externe 5V–24V voeding dus altijd aangesloten moet zijn (ook tijdens het flashen).

Pinout-tabel: Overzicht welke GPIO-pinnen op de Raspberry Pi Pico (W) en de ESP32-C3-DevKitM-1 gekoppeld zijn aan Bus 0 t/m 3, de BOOT/RESET/MODE knoppen en de status-LEDs.