---
riddle:
  goal: Pass the phone screen on Friday
  tell: Interview prep. Hints only, never the answer unless I ask.
  persona: tutor
---

# Two sum

Return the indices of the two numbers that add up to target.

```python
def two_sum(nums, target):
    for i in range(len(nums)):
        for j in range(len(nums)):
            if nums[i] + nums[j] == target:
                return [i, j]
```

I think this is done.
