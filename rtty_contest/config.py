"""Toți parametrii generatorului, într-un singur obiect (Config), cu validare."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Optional, Tuple

MIN_SAMPLE_RATE = 1000      # sub această valoare nu mai încap stațiile (shift 170 Hz + margini)
WAV_MAX_BYTES = 2 ** 32 - 1


def max_minutes_for_wav(sample_rate: int) -> int:
    """Durata maximă (minute) care încape într-un WAV standard (dimensiuni pe 32 de biți)."""
    return (WAV_MAX_BYTES - 36) // (sample_rate * 4 * 60)


@dataclass
class Config:
    # --- Concurs ---
    sample_rate: int = 6400                 # lățimea de bandă a streamului IQ (-fs/2 .. +fs/2)
    duration_min: int = 60
    stations: int = 100                     # stații unice
    max_concurrent: int = 20                # max. stații care „țin” o frecvență (RUN) simultan
    avg_concurrent: float = 14              # ocuparea medie țintă (stații RUN)
    min_center_spacing_hz: float = 85.0     # distanța minimă între centrele stațiilor active simultan
    min_tone_spacing_hz: float = 30.0       # distanța minimă între oricare două tonuri active simultan
    seed: Optional[int] = None              # None = aleator; valoarea folosită se salvează în JSON

    # --- Indicative ---
    callsign_file: Optional[str] = "MASTER.SCP"   # căutat în directorul curent, apoi în rădăcina proiectului;
                                                  # None = indicative sintetice
    allow_portable_calls: bool = True             # include indicative cu "/" (ex. GM0FRT/P)

    # --- Semnal RTTY ---
    baud_rate: float = 45.45
    shift_hz: float = 170.0
    stop_bits: float = 1.5
    usos: bool = True                       # Unshift-On-Space la emisie
    shaping_fraction: float = 0.5           # netezirea tranzițiilor mark/space (fracțiune de bit; 0 = bruscă)

    # --- Structura QSO-urilor ---
    run_duration_sec: Tuple[int, int] = (180, 900)
    max_runs_per_station: int = 2
    p_no_answer: float = 0.35               # CQ fără răspuns
    p_direct_caller: float = 0.55           # după "TU QRZ?" răspunde direct altă stație
    max_caller_offset_hz: float = 10.0      # cât de departe de frecvența RUN cheamă stațiile S&P
    turnaround_sec: Tuple[float, float] = (0.4, 1.8)
    cq_listen_sec: Tuple[float, float] = (1.5, 4.0)
    qso_est_sec: float = 40.0               # fereastra estimată a unui QSO (alegerea corespondentului)

    # --- Propagare și interferențe ---
    noise_level: float = 0.02               # AWGN, deviația standard pe componentă
    snr_ref_bw_hz: float = 2500.0
    snr_db_range: Tuple[float, float] = (-3.0, 22.0)   # SNR mediu al stațiilor, fără fading
    snr_jitter_db: float = 3.0
    qrn_intensity: float = 0.40
    drift: bool = True
    drift_prob: float = 0.25
    max_drift_hz: float = 12.0
    qsb: bool = True
    selective_fading: bool = True
    selective_fading_depth: float = 0.6
    cw_qrm: bool = True
    cw_events_per_min: float = 0.35
    cw_snr_db_range: Tuple[float, float] = (5.0, 25.0)
    output_gain: float = 0.70

    @property
    def duration_sec(self) -> int:
        return self.duration_min * 60

    @property
    def total_samples(self) -> int:
        return self.duration_sec * self.sample_rate

    @property
    def samples_per_bit(self) -> float:
        return self.sample_rate / self.baud_rate

    def validate(self) -> list:
        """Întoarce lista de erori (goală dacă parametrii sunt în regulă)."""
        errors = []
        if self.duration_min < 1:
            errors.append("--minutes trebuie sa fie cel putin 1")
        if self.stations < 2:
            errors.append("--stations trebuie sa fie cel putin 2")
        if self.max_concurrent < 1:
            errors.append("--max-concurrent trebuie sa fie cel putin 1")
        if not 0 < self.avg_concurrent <= self.max_concurrent:
            errors.append(f"--avg-concurrent trebuie sa fie intre 0 si --max-concurrent ({self.max_concurrent})")
        if self.sample_rate < MIN_SAMPLE_RATE:
            errors.append(f"--sample-rate trebuie sa fie cel putin {MIN_SAMPLE_RATE} Hz")
        if self.snr_db_range[0] > self.snr_db_range[1]:
            errors.append("--snr-min nu poate fi mai mare decat --snr-max")
        if self.seed is not None and self.seed < 0:
            errors.append("--seed trebuie sa fie un numar pozitiv")
        if self.sample_rate >= MIN_SAMPLE_RATE and self.duration_min > max_minutes_for_wav(self.sample_rate):
            errors.append(f"un WAV standard e limitat la 4 GiB: la {self.sample_rate} Hz durata maxima este "
                          f"{max_minutes_for_wav(self.sample_rate)} minute")
        return errors

    def to_dict(self) -> dict:
        return asdict(self)
