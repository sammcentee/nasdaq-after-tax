<div align="center">

# ![Nasdaq After Tax](docs/assets/readme-header.svg)

**A historical comparison of direct Nasdaq-100 share ownership and an accumulating ETF, after modeled Irish taxes and costs.**

€1,000/month initially · Annual Irish CPI reviews · 16 years · €210,936.48 contributed

[Summary report](historical/results/latest/report.pdf) · [Results table](historical/results/latest/comparison.csv) · [Reproduction guide](docs/REPRODUCING.md)

</div>

## The question

How much cash remains after tax when an Irish investor obtains Nasdaq-100 exposure through an accumulating ETF or direct company shares?

The two routes have different tax treatment in this model. The investor incurs fund tax on ETF gains, including tax at eight-year anniversaries without a sale. Direct shares incur capital gains tax on disposals and separate tax on dividends. Direct ownership also permits sales that realize losses or use the annual capital gains exemption.

The study compares these routes over **30 September 2010 to 30 September 2026**. It reconstructs portfolios through time, applies contributions, trades, dividends, taxes and costs, then sells all remaining assets. This is a historical simulation under fixed assumptions.

The portfolios do not have identical investment exposures. Direct-share holdings can drift from index weights and retain companies after they leave the index. Differences in final cash therefore include investment decisions as well as tax treatment.

## Investment setup

Each strategy receives **192 monthly contributions totaling €210,936.48**. The monthly amount starts at €1,000. Each September, the model adjusts it using the August Irish Consumer Price Index (CPI) published before that review. CPI measures changes in consumer prices. Both inflation and deflation affect the contribution amount.

The ETF benchmark is **[iShares NASDAQ 100 UCITS ETF USD (Acc)](https://www.ishares.com/uk/individual/en/products/253741/ishares-nasdaq-100-ucits-etf)**, ISIN **IE00B53SZB19**. It is based in Ireland. “Accumulating” means the fund reinvests dividends within the fund instead of paying them to the investor. The same share class trades as **CNDX** in London (USD) and **SXRV** on Xetra (EUR).

The ETF simulation uses the issuer's daily **net asset value (NAV)**, converted to euros with ECB exchange rates. NAV is the value of the fund's assets after liabilities, per fund share. It is net of fund expenses and fund-level taxes. It is not a guaranteed price for a market order.

The direct-share simulations use historical Nasdaq-100 membership and available target weights. A target weight is the intended proportion of portfolio value in a security. New contributions and available reinvestment cash buy eligible current members below their targets. Missing target weights can leave cash uninvested.

The model does not routinely sell every holding above its target. A successful company can become a larger part of the portfolio. These portfolios are approximate replicas of the index.

## Headline results

The figures show **cash remaining after the final sale of all assets and settlement of modeled taxes and costs**. They include the original contributions. They are nominal euros: the model does not adjust final cash for changes in purchasing power.

| Strategy | Final cash |
|:---|---:|
| Hold iShares NASDAQ 100 UCITS ETF (Acc) | **€754,335** |
| Hold direct shares and retain departed stocks | **€951,188** |
| Monthly loss reviews | **€981,304** |
| Monthly loss reviews; December gains, departed stocks first | **€993,051** |
| Weekly loss reviews; December gains in current stocks | **€950,234** |

The sections below define each strategy. A “review” is a scheduled check for an eligible trade. It does not mean that the model sells shares on every review date.

![Final cash after modeled taxes and costs](historical/results/latest/strategy_comparison.png)

### 1. Hold the accumulating ETF — €754,335

Monthly contributions buy the ETF. Dividends remain inside the fund. Each purchase creates a separate acquisition, with its own cost and eight-year tax anniversary.

The model applies **38% fund tax** to taxable gains. At an eight-year anniversary, **deemed disposal** creates a tax event even though the investor still holds the units. Interim tax payments reduce the capital available to remain invested. The ETF model accounts for prior deemed-disposal tax when it calculates later liabilities.

At the end of the study, the model sells the remaining ETF units and settles the final liability. The reported €754,335 is the resulting cash balance.

### 2. Hold direct shares and retain departed stocks — €951,188

This is the direct-share baseline. Contributions buy eligible Nasdaq-100 shares below their target weights. Net dividends return to the portfolio after modeled investor tax.

A **departed stock** is a company that leaves the Nasdaq-100 after the portfolio acquires it. This baseline keeps those shares. It makes no voluntary sales before final liquidation, although compulsory events such as takeovers still apply.

This baseline shows the outcome of direct ownership without the additional voluntary sale rules. Its difference from the ETF already includes different holdings, dividend treatment, costs and tax.

### 3. Monthly loss reviews — €981,304

This strategy adds two rules to the direct-share baseline: monthly checks for loss sales, and quarterly checks for sales of departed stocks.

A **loss review** checks whether a holding is worth less than its modeled euro cost basis. Cost basis is the acquisition cost used to calculate a taxable gain or loss. A fall from a recent market peak alone does not qualify.

The monthly checks occur on scheduled contribution dates. At the signal price, the estimated loss on the whole holding must reach **both 5% of its cost basis and €25**. Recent purchases of the same share class can prevent a sale. An eligible order sells the whole holding at a later eligible session, whose actual price determines the realized result.

For example, a holding with a €1,000 cost basis and an estimated net sale value of €940 has a €60 loss. It meets both loss thresholds. The model can schedule a sale if the other eligibility rules also permit it. This is an illustrative example, separate from the study results.

A loss becomes **realized** when a sale occurs. The model can offset eligible realized losses against capital gains. It carries unused allowable losses into later tax years. It does not treat the loss as an immediate cash refund.

After an actual loss sale, the model blocks voluntary purchases of the same share class for 29 days. Available proceeds can buy other eligible shares below target. This changes the portfolio's investment exposure as well as its tax position. The model's share-matching rules remain assumptions, not a Revenue decision.

The quarterly departure rule reviews former members at the end of March, June, September and December, with calendar adjustments. It seeks whole-holding sales within known losses and the unused annual exemption, with no planned additional CGT. A later execution price can still create tax. A departure does not automatically trigger an immediate sale.

### 4. Monthly loss reviews plus December gain sales — €993,051

This strategy keeps the monthly loss and quarterly departure rules. It also checks for profitable sales on **15 December, or the previous weekday**.

The purpose is to use available losses and the **€1,270 annual capital gains exemption**. The exemption shelters an amount of gains, rather than sale proceeds. It is not a €1,270 cash payment. Unused exemption does not accumulate for future years in the model.

The model applies current and carried losses before the exemption. It estimates how much additional gain can fit within that capacity. Sales can cover part of a holding. The model matches disposals to acquisition lots under its share-matching rules. An acquisition lot is a group of shares bought together with a recorded cost.

For illustration, a €1,270 realized gain with no other gains or losses uses the full modeled exemption and produces no CGT. The sale proceeds can be much larger than €1,270 because they also return the acquisition cost. Eligibility restrictions and actual execution prices still matter.

December candidates rank departed stocks first. Current holdings then rank by their euro value above target, largest first. Holdings below target remain eligible but rank last. Proceeds from departed stocks move toward eligible current members below target. For eligible current holdings, the strategy seeks to replace the shares sold and record a new acquisition basis. Sale and replacement orders execute at later eligible sessions.

A higher acquisition basis can reduce a later taxable gain. However, trade costs, missed price movements and different holdings also affect the final balance. A gain review does not guarantee a better outcome.

### 5. Weekly loss reviews plus December gain sales in current stocks — €950,234

This strategy checks for loss sales on a weekly Friday schedule. It retains the quarterly departure reviews. Its December gain rule considers eligible current target holdings and seeks to replace the shares sold.

The December selection rule also differs from strategy 4. It ranks candidates by estimated gain per euro of sale proceeds, rather than prioritizing departed holdings. Recent purchases, losing acquisition lots and other eligibility checks can prevent trades.

The difference between strategies 4 and 5 therefore includes **both review frequency and the December sale rule**. It does not isolate the effect of weekly versus monthly reviews. More frequent checks do not necessarily increase final wealth.

The weekly-loss case without December gain sales finishes at **€984,295**, above the monthly-loss case. Adding the December replacement rule to that weekly case reduces final cash by **€34,061**. These matched results show why the two rules need separate comparisons.

## What the differences mean

The monthly strategy with December gain sales has the highest final cash among these five headline cases. This does not establish an optimal strategy. The wider study includes additional cases and controls.

One diagnostic case finishes higher at **€996,346**. It combines monthly loss reviews with December gain sales and replacement of current shares. Its loss threshold is €1, rather than both 5% and €25. This is another retrospective result, not evidence of an optimal threshold.

The €981,304 monthly-loss case also includes quarterly departure management. Its full improvement over the €951,188 baseline cannot be attributed to loss sales alone. The saved [matched comparisons](historical/results/latest/marginal_effects.csv) separate these rule changes:

- Add quarterly departure management to the baseline: **€27,350** more final cash.
- Add monthly loss reviews to that departure-management case: **€2,766** more final cash.
- Add the December departed-first gain rule to the monthly-loss case: **€11,747** more final cash.

Each comparison repeats the complete portfolio simulation with one rule changed. These amounts are rounded differences from the saved results. These three steps form one chain and sum to the **€41,863** gap between strategy 4 and the baseline. Each effect depends on the other rules already in place. For example, monthly loss reviews add **€13,969** when the December departed-first rule is already present. Effects from different comparison paths cannot simply be added together.

An increase in final cash is not a measure of tax savings alone. A sale changes the timing of tax, the shares held, fees and subsequent reinvestment. A strategy can finish with more wealth while also paying more total tax. The [results CSV](historical/results/latest/comparison.csv) reports tax and transaction costs separately.

Final cash is also different from an annual return. Contributions enter at different dates, so the final balance divided by total contributions is not an annualized performance measure.

## Tax and cost assumptions

These are fixed assumptions for the comparison. They do not reconstruct each year's legislation or every investor's personal tax position.

| Item | Treatment in the main study |
|:---|:---|
| Direct-share capital gains | 33% CGT on taxable realized gains, with loss relief and a €1,270 annual exemption. No unrelated gains consume the exemption. |
| Direct-share dividends | 52.35% modeled investor tax, with foreign withholding credits. Net dividends become available for reinvestment. |
| ETF gains | 38% fund tax, including deemed disposal at each purchase's eight-year anniversary and tax on final disposal. |
| Currency conversion | 0.15% FX fee on each non-euro market purchase or sale of direct shares. Compulsory corporate cash receipts incur no trade fee. |
| Other trade costs | No added spread or slippage in the reference case. Separate controls add market-trade costs. |
| ETF expenses | Already reflected in NAV, together with fund-level tax effects. The model does not deduct these expenses a second time. |
| Order execution | Share orders execute after the signal date. Actual execution prices determine gains, losses and costs. |
| Tax payments | The model reserves tax and approximates CGT payment dates with January settlements. This differs from the statutory payment calendar. |

A **spread** is the gap between purchase and sale quotes. **Slippage** is the difference between an expected price and the execution price. Their absence from the reference case is an assumption about costs.

## Limits of the evidence

**The results are provisional historical simulations, not forecasts.** Values rounded to the nearest euro describe output precision, rather than certainty about real-world outcomes.

- **Different exposures:** direct portfolios can retain departed stocks and become concentrated in successful companies. The ETF comparison does not hold investment risk constant.
- **Incomplete inputs:** some prices, dividends, historical weights and corporate-action tax treatments remain incomplete or approximate. The total effect is unknown.
- **Information dates:** historical source publication dates sometimes require assumptions. A reconstructed target is not proof that an investor could obtain it at that time.
- **Execution assumptions:** fractional orders, historical broker access and the ability to trade each security require further evidence. NAV and reference FX rates are not guaranteed execution prices.
- **Period and strategy selection:** the strategies reuse the same historical record. They do not provide independent forecasts or an untouched validation sample.
- **Sensitivity to assumptions:** other periods, costs and trade dates can change both the balances and the order of strategies.

The saved checks assess arithmetic, ledgers, replay consistency and selected model rules. They do not establish complete market data or certify tax compliance. The [robustness results](historical/results/latest/robustness.csv) and [reproduction guide](docs/REPRODUCING.md) describe further controls and evidence.

## Reports and supporting evidence

- [Two-page summary report](historical/results/latest/report.pdf): headline results and study limits.
- [Comparison CSV](historical/results/latest/comparison.csv): final cash, total modeled investor tax and transaction costs.
- [Matched comparisons](historical/results/latest/marginal_effects.csv): complete portfolio replays with one rule changed.
- [Annual tax ledger](historical/results/latest/annual_tax_and_exemptions.csv): realized gains, losses, exemption use and carried losses.
- [Policy definitions](historical/results/latest/policy_definitions.json): exact configurations for the stock cases and controls.
- [Reproduction guide](docs/REPRODUCING.md): environment setup, replay commands, checks and source records.

## Sources and license

Sources include Quantiacs, historical membership research, iShares and SEC fund records, Yahoo Finance, Nasdaq/FRED, ECB exchange rates and Irish CPI from the Central Statistics Office. See the [source credits and third-party notices](THIRD_PARTY_NOTICES.md) and [CPI source notes](historical/inflation/README.md).

Original source code and documentation use the [MIT License](LICENSE). Third-party software, data, documents and derived results retain their separate terms.

**Research only. No tax, legal or investment advice.** Read the [legal notice](LEGAL.md).
