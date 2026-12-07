# Ryzen 9000 Sweet-Spot Tuner v1.1.1-alpha – Release Notes

Fixes from the first real full run on a Ryzen 9 9950X.

* **Search tests now really load the core:** the mixed test used to find each core's edge was ~99 % idle (microsecond kernels, millisecond sleeps). It now runs 100 ms time slices per pattern (~95 % load), so too-deep values no longer pass.
* **Fewer freezes:** smaller probe steps (-5/-4/-3), +3 back-off after a deep-test error, and Standard deep-tests every core at its edge.
* **Resume after a freeze or stop:** reboot, press Start with the same settings, and the run continues where it stopped (max. 48 h).
* **Curve Shaper reminder:** set it to Auto before tuning; results are only valid with the BIOS settings used during tuning.
* Standard now takes ~2 h 20 min. Simulation: 0/480 cores below their true limit.

Details: CHANGELOG.md · Testing: TESTER_GUIDE.md
