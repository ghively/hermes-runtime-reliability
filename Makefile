.PHONY: run test upstream

run:             ## every case: reproduce the bug, then verify the fix (offline)
	python3 -m hrr

test:            ## the regression tests
	python3 -m unittest discover -s tests -v

upstream:        ## tie each case to pinned upstream source (downloads a few files once)
	python3 -m hrr upstream
