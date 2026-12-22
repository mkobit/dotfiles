# Immutability and value types

Records are shallowly immutable. Copy mutable components in the canonical constructor if the type owns a snapshot.
Check compatibility before replacing a class: record accessors, generated equality, and serialization can change its contract.

Use `List.copyOf` for JDK-only code or prefer Guava's `ImmutableList.copyOf` when the project already uses it.
Both reject null elements; neither makes the elements immutable.
Use an AutoValue builder for optional fields if the project already uses AutoValue.
Do not add Guava or AutoValue solely to modernize a value type.
