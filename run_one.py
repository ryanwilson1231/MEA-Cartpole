import sys, importlib, common as C
mods = {"null":"method1_rest_and_burst","rest_burst":"method1_rest_and_burst","m1_sham":"method1_rest_and_burst",
        "m2_method":"method2_percentile_bar","m2_sham":"method2_percentile_bar",
        "adaptive":"method3_eligibility_pairs","random_pair":"method3_eligibility_pairs"}
name, seed = sys.argv[1], int(sys.argv[2])
C.run_or_load(name, importlib.import_module(mods[name]).conditions()[name], seed, 40)
