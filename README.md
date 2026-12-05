<div align="center">

# Nasdaq After Tax

**An Irish tax study of two ways to invest in the Nasdaq-100.**

30 September 2010 to 30 September 2026 · €210,936.48 contributed

**[Download Excel](excel/Nasdaq%20After%20Tax.xlsx?raw=true)** · [Read the report](historical/results/latest/report.pdf) · [Reproduce the study](docs/REPRODUCING.md)

</div>

## Five headline results

Each strategy starts at €1,000 per month. The model adjusts contributions each September with Irish inflation. Final cash includes contributions and reflects the sale of all holdings, taxes and costs.

The ETF uses issuer NAV converted at ECB exchange rates, with zero trade costs. The stock model charges a 0.15% fee on non-euro trades. All figures use nominal euros.

| Strategy | Final cash |
| :--- | ---: |
| Hold the iShares Nasdaq-100 accumulating ETF (CNDX / SXRV) | €754,335 |
| Hold direct shares, including stocks that leave the index | €951,188 |
| Check monthly for tax-loss sales | €981,304 |
| Monthly tax-loss checks and December gain checks, former index stocks first | **€993,051** |
| Weekly tax-loss checks and December gain checks for current index stocks | €950,234 |

If shares cost €1,000 and sell for €940, the sale creates a €60 loss. An eligible loss can reduce taxable gains. All three strategies with loss checks also check each quarter for sales of stocks that left the index.

In December, the two strategies with gain checks look for profitable sales that use available losses or the annual exemption.

## Inside the workbook

Choose one strategy on **Summary** and change the blue inputs on **Parameters**. The ETF recalculates its deposits, purchases, cash and tax. Stock results use the deposits, trades and lot matches from the Python replay. Stock inputs change cash costs and taxes on that record.

## Study assumptions

The model uses fixed rates of 33% for capital gains on shares, 52.35% for share dividends and 38% for ETF gains. It applies the €1,270 annual exemption to eligible gains on shares. It also checks ETF gains for tax every eight years for each purchase.

The direct portfolios can hold different shares and weights from the ETF. The results reflect those differences as well as taxes and costs. Historical prices, dividends and weights have gaps.

---

Research only. [Source credits and terms](THIRD_PARTY_NOTICES.md) · [MIT License](LICENSE) · [Legal notice](LEGAL.md)
