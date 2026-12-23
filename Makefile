.PHONY: test doctor fps rust run clean

test:
	python3 dev.py test

doctor:
	python3 dev.py doctor

fps:
	python3 dev.py fps-report

rust:
	python3 dev.py build-rust

run:
	python3 dev.py run

clean:
	python3 dev.py clean
