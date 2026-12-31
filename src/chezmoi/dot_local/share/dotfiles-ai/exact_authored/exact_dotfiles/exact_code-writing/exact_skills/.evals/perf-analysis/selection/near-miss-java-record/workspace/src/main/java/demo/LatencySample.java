package demo;

import java.util.Objects;

/** One row of a profiler export. */
public final class LatencySample {
    private final String operation;
    private final long nanos;

    public LatencySample(String operation, long nanos) {
        this.operation = Objects.requireNonNull(operation);
        if (nanos < 0) {
            throw new IllegalArgumentException("nanos must not be negative");
        }
        this.nanos = nanos;
    }

    public String operation() {
        return operation;
    }

    public long nanos() {
        return nanos;
    }

    @Override
    public boolean equals(Object other) {
        return other instanceof LatencySample sample
                && operation.equals(sample.operation)
                && nanos == sample.nanos;
    }

    @Override
    public int hashCode() {
        return Objects.hash(operation, nanos);
    }
}
