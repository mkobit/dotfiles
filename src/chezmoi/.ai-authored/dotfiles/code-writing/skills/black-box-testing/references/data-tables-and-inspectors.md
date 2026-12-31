# Data tables and collection inspectors

| Test framework | Case table | Collection inspector |
| --- | --- | --- |
| Kotlin and Kotest | `withData` or `forAll(row(...))` | `forExactly`, `forAtLeastOne`, `shouldContainExactlyInAnyOrder` |
| JUnit 5 and AssertJ | `@ParameterizedTest` with `@MethodSource` or `@CsvSource` | `extracting`, `satisfiesExactly`, `satisfiesExactlyInAnyOrder`, `allSatisfy` |
| pytest | `@pytest.mark.parametrize` with case IDs | Equality or sequence predicates |
| Vitest or Jest | `test.each` | Structural array matchers |

Use an inspector that preserves the contract for order and duplicates.
If you use a test double, put it beyond the side effect that the test needs to observe.
