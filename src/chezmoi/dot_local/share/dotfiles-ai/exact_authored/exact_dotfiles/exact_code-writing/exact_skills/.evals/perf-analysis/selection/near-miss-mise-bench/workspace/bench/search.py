import argparse
import timeit

parser = argparse.ArgumentParser()
parser.add_argument("--rounds", type=int, default=1)
rounds = parser.parse_args().rounds
print(min(timeit.repeat("sorted(range(1000, 0, -1))", number=1000, repeat=rounds)))
