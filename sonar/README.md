# Sonar

Your coding agents each work in their own copy of the repo, and each one's tests pass. Will their
work still pass once it's combined? Sonar will tell you before anyone merges.

So far it has the part that works out who is responsible. [clash.blood](app/clash.blood) takes a
group of agents whose combined work breaks the tests, and leaves out one at a time until only the
agents that matter remain.

It's written in [Blood](https://github.com/anomalyco/blood) 0.0.19. To check it:

```sh
blood check && blood test sonar --release
```
