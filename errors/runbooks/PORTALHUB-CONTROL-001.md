# PORTALHUB-CONTROL-001: Portalhub control action denied

## Error DSL

```log-error-dsl
{"category": "CONTRACT", "causes": "Control request came from a non-loopback client without PORTAHUB_TOKEN, or the unit/action was not allowlisted.", "code": "PORTALHUB-CONTROL-001", "doNot": ["Do not disable the control gate or CORS contract", "Do not put credentials in browser payloads"], "meaning": "A VM or system action was requested without satisfying the loopback/token control gate.", "owner": "semcod/portalhub", "relatedEventTypes": ["error_raised"], "remediation": "Use a loopback client or configure PORTAHUB_TOKEN; allow systemd units with PORTAHUB_UNITS; retry within the offered actions.", "schema": "wellmanifest.logs/error/v1", "severity": "ERROR", "title": "Portalhub control action denied", "verification": ["wellman check", "python3 -m pytest -q"], "version": 2}
```

## Situation

A VM or system action was requested without satisfying the loopback/token control gate.

## Safe resolution

1. U
2. s
3. e
4.  
5. a
6.  
7. l
8. o
9. o
10. p
11. b
12. a
13. c
14. k
15.  
16. c
17. l
18. i
19. e
20. n
21. t
22.  
23. o
24. r
25.  
26. c
27. o
28. n
29. f
30. i
31. g
32. u
33. r
34. e
35.  
36. P
37. O
38. R
39. T
40. A
41. H
42. U
43. B
44. _
45. T
46. O
47. K
48. E
49. N
50. ;
51.  
52. a
53. l
54. l
55. o
56. w
57.  
58. s
59. y
60. s
61. t
62. e
63. m
64. d
65.  
66. u
67. n
68. i
69. t
70. s
71.  
72. w
73. i
74. t
75. h
76.  
77. P
78. O
79. R
80. T
81. A
82. H
83. U
84. B
85. _
86. U
87. N
88. I
89. T
90. S
91. ;
92.  
93. r
94. e
95. t
96. r
97. y
98.  
99. w
100. i
101. t
102. h
103. i
104. n
105.  
106. t
107. h
108. e
109.  
110. o
111. f
112. f
113. e
114. r
115. e
116. d
117.  
118. a
119. c
120. t
121. i
122. o
123. n
124. s
125. .

## Verification

Run `wellman check` and the repository test suite.

## Do not

Do not bypass the control gate, CORS contract, or governed verification.
