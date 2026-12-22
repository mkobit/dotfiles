package docker

default allow := false

allow if input.local

allow if {
    input.image.isCanonical
    input.image.host == "public.ecr.aws"
}

decision := {"allow": allow}
