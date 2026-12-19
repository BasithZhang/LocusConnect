# Early warning: a learned crowd detector (offline test, 20 Dec 2026)

Not part of the running app. The app's default is still DBSCAN + Grid.

**Question.** Can any method reach: caught >= 90 %, false <= 10 %, alert within 2 s for >= 90 % of events, in every crowd?

**Answer.** Not with the strict rule (5 people in a 1 m2 circle for 2 s). The learned detector reaches the first two
in all crowds of 40 to 600 people. Its strict false-alert share is 29-80 %; counted with one person of tolerance (false only when
3 people or fewer stood in 1 m2 within 1.5 m) it is 2-10 %.

**Data.** JuPedSim crowds with the fitted UWB noise. Training seeds 301-339, settings chosen on seeds 340-353, one test on
seeds 401-420 (110 runs, 2,873 events, `final_test.json`). Sizes 50 and 450 were never trained on.

**Detector.** Per tag: the raw fixes of the last 3 s of that person and the 9 nearest, into a small network (6 averaged).
Training positives: 5 or more people now; spots with exactly 4 weigh 0.1. An alert starts at P >= 0.55, is kept at >= 0.50 and clears after 1.6 s
(`freeze.json`, fixed before the test).

**Simulator fix.** `scripts/live_sim.py` counted bodies on the lines to every anchor of the venue. At NYCU (55 anchors) that made
almost every reading an outlier in a big crowd. Now only the 4 nearest anchors count. Classroom results are unaffected; NYCU results
made before this fix (including `evaluation/density_methods_5.json`, "Larger layouts") are too pessimistic.

**Limits.** Simulated crowds and simulated noise only; NYCU uses the noise measured in the classroom; few events at 25 people (55);
the tolerance rule proves little in dense rooms (a random alert would be 15 % false at 75 people, 68-90 % at NYCU).

**Files.** `rec4.py` records runs, `data4.py` + `resim.py` add noise draws, `train4.py` trains (PyTorch), `eval5.py` picks settings, `final.py` is the test,
`act.py` the 30 s check. Scripts are kept as run; they expect `recordings/better2*`.
