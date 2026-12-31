# Pattern matching and records

[JEP 394](https://openjdk.org/jeps/394) added stable patterns for `instanceof` in JDK 16.
Sealed types are stable in JDK 17 ([JEP 409](https://openjdk.org/jeps/409)).
Pattern matching for `switch`, including `case null`, and record patterns are stable in JDK 21 ([JEP 441](https://openjdk.org/jeps/441), [JEP 440](https://openjdk.org/jeps/440)).

Check null handling when replacing an `instanceof` chain with a switch.
A pattern switch without `case null` can throw for null even when a sealed hierarchy makes it exhaustive.
