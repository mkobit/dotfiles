package docker

default allow := false

allow if input.local

allow if {
    input.image.isCanonical
    regex.match(`^[0-9]+\.[0-9]+\.[0-9]+(-full)?$`, input.image.tag)
}

decision := {"allow": allow}
