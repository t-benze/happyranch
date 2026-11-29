package main

import "testing"

func assertHomeListenerCensus(t *testing.T, pid int, phase string) {
	t.Helper()
	t.Log("Linux /proc census unavailable; native Mac process census is separate")
}
