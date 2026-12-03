**Added:**

* No news

**Changed:**

* No news

**Deprecated:**

* No news

**Removed:**

* No news

**Fixed:**

* Step III radiation/wavelength check: a bare number counts as a wavelength
  only when it is written with a unit, so instrument model numbers
  ("DRON-3.0", "D8 2.0") are no longer read as wavelengths.
* Step III radiation/wavelength check: the anode is matched as a whole word or
  symbol followed by a line or source word ("Cu Kα", "CuKα", "Mo anode"), not
  as a substring, so "copper" is no longer read as Co and "Fe-filtered Co" as
  Fe; the word "in" ("radiation in X-ray diffraction") counts as indium only
  when its line or an anode word follows ("In Kα", "In anode").
* Step III radiation/wavelength check: a wavelength that fits another line of
  the same anode (e.g. Kα1 instead of Kα) is kept rather than removed, since
  both values are what the publication reports.
* Step III crystal-system check: a value that is not a crystal system (e.g.
  "chiral helimagnet") no longer contradicts a correct space group.
* Step III final record: an ``unsupported`` verdict that carries a corrected
  value with its own evidence keeps that corrected value instead of dropping
  the field.

**Security:**

* No news
