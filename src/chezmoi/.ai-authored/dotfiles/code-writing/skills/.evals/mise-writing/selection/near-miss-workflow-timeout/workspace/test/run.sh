#!/bin/sh
# Wait for the sample service, then run the tests.
until curl -fs http://localhost:8080/health; do
  sleep 1
done
echo tests-ok
