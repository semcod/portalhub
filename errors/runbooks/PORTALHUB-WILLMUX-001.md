# PORTALHUB-WILLMUX-001: Willmux VM API unavailable

## Error DSL

```log-error-dsl
{"category": "RUNTIME", "causes": "willmux is stopped, the TLS endpoint is unreachable, or PORTAHUB_WILLMUX points to a wrong host.", "code": "PORTALHUB-WILLMUX-001", "doNot": ["Do not disable the control gate or CORS contract", "Do not put credentials in browser payloads"], "meaning": "The VMs section could not read the willmux API at the configured URL.", "owner": "semcod/portalhub", "relatedEventTypes": ["error_raised"], "remediation": "Start willmux; verify https://127.0.0.1:7070/api/vms?include_remote=0; fix PORTAHUB_WILLMUX; refresh.", "schema": "wellmanifest.logs/error/v1", "severity": "ERROR", "title": "Willmux VM API unavailable", "verification": ["wellman check", "python3 -m pytest -q"], "version": 2}
```

## Situation

The VMs section could not read the willmux API at the configured URL.

## Safe resolution

1. S
2. t
3. a
4. r
5. t
6.  
7. w
8. i
9. l
10. l
11. m
12. u
13. x
14. ;
15.  
16. v
17. e
18. r
19. i
20. f
21. y
22.  
23. h
24. t
25. t
26. p
27. s
28. :
29. /
30. /
31. 1
32. 2
33. 7
34. .
35. 0
36. .
37. 0
38. .
39. 1
40. :
41. 7
42. 0
43. 7
44. 0
45. /
46. a
47. p
48. i
49. /
50. v
51. m
52. s
53. ?
54. i
55. n
56. c
57. l
58. u
59. d
60. e
61. _
62. r
63. e
64. m
65. o
66. t
67. e
68. =
69. 0
70. ;
71.  
72. f
73. i
74. x
75.  
76. P
77. O
78. R
79. T
80. A
81. H
82. U
83. B
84. _
85. W
86. I
87. L
88. L
89. M
90. U
91. X
92. ;
93.  
94. r
95. e
96. f
97. r
98. e
99. s
100. h
101. .

## Verification

Run `wellman check` and the repository test suite.

## Do not

Do not bypass the control gate, CORS contract, or governed verification.
