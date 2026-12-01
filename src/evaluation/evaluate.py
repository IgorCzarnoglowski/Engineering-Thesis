from scipy.stats import spearmanr
import pandas as pd
import os
from sklearn.metrics import classification_report, f1_score
import numpy as np
from lifelines import CoxPHFitter


'''DIRECTORY = '../../data/enriched'
DATA_ARRAY = []

for file in os.listdir(DIRECTORY):
    file_path = os.path.join(DIRECTORY, file)
    DATA_ARRAY.append(pd.read_csv(file_path))

compacted_data = pd.concat(DATA_ARRAY, ignore_index=True)
'''

def evaluate_spearman(df: pd.DataFrame):
    spearman_results = {} 
    price_cols = ['initial price', '+5 min', '+10 min', '+15 min', '+30 min', '+60 min']
    minutes = [0, 5, 10, 15, 30, 60]
    new_df = df.dropna(subset=['rate', '+60 min']).copy()
    new_df[price_cols] = new_df[price_cols].ffill(axis=1)
    ret_cols = []
    for c, m in zip(price_cols[1:], minutes[1:]):
        col = f'ret_{m}m'
        new_df[col] = (new_df[c] / new_df['initial price'] - 1) * 100
        ret_cols.append(col)
    for c in ret_cols:
        rate, p_val = spearmanr(new_df['rate'], new_df[c])
        spearman_results[c] = (round(rate,4), round(p_val,4))
    return pd.DataFrame(spearman_results.items(), columns=['ret', 'spearman'])


def evaluate_directional_accuracy(df: pd.DataFrame):
    directional_accuracy_results = {}
    price_cols = ['initial price', '+5 min', '+10 min', '+15 min', '+30 min', '+60 min']
    minutes = [5, 10, 15, 30, 60]

    new_df = df.dropna(subset=['rate'] + price_cols, how="any").copy()

    predicted_up = new_df['rate'] > 0

    for c, m in zip(price_cols[1:], minutes):
        ret = (new_df[c] / new_df['initial price'] - 1)

        mask = (new_df['rate'] != 0) & (ret != 0)
        pred = predicted_up[mask]
        actual_up = ret[mask] > 0

        acc = (pred == actual_up).mean()
        n = mask.sum()
        directional_accuracy_results[f"ret_{m}m"] = acc
    return directional_accuracy_results


def evaluate_f1_macro(df: pd.DataFrame):
    companies = df["company_name"]
    predicted = df["company_name_predicted"].fillna("Nan")
    labels = sorted(companies.dropna().unique())

    f1_macro = f1_score(companies, predicted, labels=labels, average='macro', zero_division=0)
    companies_breakdown = classification_report(companies, predicted, labels=labels, zero_division=0, output_dict=True)
    companies_breakdown_df = pd.DataFrame(companies_breakdown).transpose()
    return companies_breakdown_df, f1_macro


def evaluate_transfer_entropy(df: pd.DataFrame):
    price_cols = ['initial price', '+5 min', '+10 min', '+15 min', '+30 min', '+60 min']
    df = df.dropna(subset=['rate', '+60 min']).copy() # remove empty rate which means no company classification and empty +60 min which means end of sesion
    df[price_cols] = df[price_cols].ffill(axis=1)

    #Dividing rate values into discrete values
    rate_bins = [-10,-4,3,10]
    labels = [-1,0,1]
    df['rate'] = pd.cut(df['rate'], bins=rate_bins, labels=labels, include_lowest=True).copy()

    #Making price states
    df[price_cols[1:]] = df[price_cols].pct_change(axis=1)[price_cols[1:]].copy()
    price_bins = [-np.inf, -0.005, 0.005,np.inf]
    df[price_cols[1:]] = df[price_cols[1:]].apply(lambda col: pd.cut(col, bins=price_bins, labels=labels, include_lowest=True)).copy()
    # Modelling the logaritmic function for transfer entropy
    te_dict = {}
    for i in range(1, len(price_cols[1:])):
        te = calculate_te(df, price_cols[i], price_cols[i+1])
        te_dict[price_cols[i]] = te
    te_df = pd.DataFrame.from_dict(te_dict, orient='index', columns=['transfer_entropy'])
    #print("Wyniki dla transfer Entropy: ")
    #print(te_dict)
    # Shuffle data to check results
    df_shuffled = df.copy()
    counts = [0,0,0,0]
    n = 1000
    for _ in range(n):
        df_shuffled['rate'] = df_shuffled['rate'].sample(frac=1).to_numpy()
        for j in range(1, len(price_cols[1:])):
            te = calculate_te(df_shuffled, price_cols[j], price_cols[j+1])
            if te >= te_dict[price_cols[j]]:
                counts[j-1] += 1
    shuffle = {price_cols[i]: counts[i-1]/n for i in range(1, len(price_cols[1:]))}
    shuffle_df = pd.DataFrame.from_dict(shuffle, orient='index', columns=['shuffle'])
    return te_df, shuffle_df

def calculate_te(df, y_past_col, y_future_col):
    p_cond_with_r =  pd.crosstab([df[y_past_col], df['rate']], df[y_future_col], normalize='index')
    p_cond_without_r = pd.crosstab(df[y_past_col], df[y_future_col], normalize='index')
    p_linked =  pd.crosstab([df[y_past_col], df['rate']], df[y_future_col], normalize=True)

    te = p_linked * np.log2(p_cond_with_r.div(p_cond_without_r, level=0).replace(0,1))
    return te.sum().sum()

def evaluate_cox_hazard(df: pd.DataFrame):
    coxph = CoxPHFitter(penalizer=0.1)
    coxph2 = CoxPHFitter(penalizer=0.1)
    price_cols = ['+5 min', '+10 min', '+15 min', '+30 min', '+60 min']
    minutes = [5, 10, 15, 30, 60]
    df = df.dropna(subset=['rate', '+60 min', 'company_name', 'initial price']).copy()
    df[['initial price']+ price_cols] = df[['initial price'] + price_cols].ffill(axis=1)
    THRESHOLD = 0.005

    def get_survival_metrics(row):
        initial_price = row['initial price']
        for col, m in zip(price_cols, minutes):
            if (row[col] - initial_price)/initial_price >= THRESHOLD:
                return pd.Series([m,1]) #Zwracamy 1 co oznacza, że event zaszedł. m oznacza daną minutę od init price
        return pd.Series([60,0]) # Zwracamy 0, gdy event nie zaszedł i ponieważ 60 minuta jest ostatnia to ją zwracamy

    df[['duration', 'event']] = df.apply(get_survival_metrics, axis=1)

    coxph.fit(df, duration_col='duration', event_col='event',formula='rate + source', strata='company_name')
    print(coxph.summary)
    print("C-index:", coxph.concordance_index_)
    print('-----------------------------------------------\n')

    coxph2.fit(df, duration_col='duration', event_col='event',formula='rate + source', strata='company_name')
    print(coxph2.summary)
    #df['predicted_hazard'] = coxph.predict_partial_hazard(df)
    #print(df[['ticker', 'rate', 'duration', 'event', 'predicted_hazard']].head())

    return coxph




if __name__ == "__main__":
    pd.set_option('display.max_columns', None)