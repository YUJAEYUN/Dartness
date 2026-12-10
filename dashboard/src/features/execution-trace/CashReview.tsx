import type { CashReview as Review } from "./cash-review";

export function CashReview({ review }: { review: Review }) {
  const { counts, conditions, rows, pending } = review;
  return <div className="cash-review">
    <h3>실행에 사용한 조회 조건</h3>
    <dl className="cash-conditions">
      {conditions.map(item => <div key={item.label}>
        <dt>{item.label}</dt>
        <dd>{item.value} {item.origin && <small>{item.origin}</small>}</dd>
      </div>)}
    </dl>
    {conditions.every(item => !item.origin) && <p>이 기록에는 기본값과 직접 선택을 구분하는 정보가 없습니다.</p>}
    <h3>조회 결과</h3>
    <ul className="cash-coverage" aria-label="대상 법인 처리 현황">
      <li>대상 <strong>{review.total.toLocaleString("ko-KR")}곳</strong></li>
      <li>조건 충족 <strong>{counts.document_match.toLocaleString("ko-KR")}곳</strong></li>
      <li>기준 미달 <strong>{counts.document_non_match.toLocaleString("ko-KR")}곳</strong></li>
      <li>확인 필요 <strong>{counts.needs_review.toLocaleString("ko-KR")}곳</strong></li>
      <li>미처리 <strong>{counts.not_processed.toLocaleString("ko-KR")}곳</strong></li>
    </ul>
    {review.sample && <p>지정한 법인만 조사한 공개 표본입니다.</p>}
    {review.stopped && <p>도중에 중단된 조회입니다.</p>}
    {rows.length > 0 ? <div className="cash-table-scroll" role="region" tabIndex={0} aria-label="조건 충족 법인 표">
      <table>
        <thead><tr><th scope="col">법인명</th><th scope="col">현금및현금성자산(억원)</th><th scope="col">조회 기준</th></tr></thead>
        <tbody>{rows.map(item => <tr key={item.code}>
          <th scope="row">
            <details>
              <summary>{item.name}</summary>
              <p>{item.original ? `원문 금액 ${item.original}` : "원문 금액과 단위의 별도 기록 없음"}</p>
              {item.translation && <>
                <p>공시 원화 참고표 {item.translation.referenceAmount}</p>
                <p>기말환율 1엔당 {item.translation.closingRate}원</p>
                <p>환율 기간 {item.translation.ratePeriod} · {item.translation.rateSource}</p>
              </>}
              <p>접수번호 {item.receipt}</p>
              {item.evidenceUrl
                ? <a href={item.evidenceUrl} target="_blank" rel="noreferrer">DART 금액 위치 열기 ↗</a>
                : <>{item.tableUrl && <a href={item.tableUrl} target="_blank" rel="noreferrer">DART 검증 표 열기 ↗</a>}
                  <p>근거 위치 확인 필요</p></>}
            </details>
          </th>
          <td>{item.amount}</td><td>{item.date} · {item.basis}{item.translation && " · 공시 원화 참고표"}{item.cashFlow && " · 현금흐름표 기말"}</td>
        </tr>)}</tbody>
      </table>
    </div> : <p>이 기록에서 조건 충족으로 확인한 법인이 없습니다.</p>}
    {pending.length > 0 && <details className="cash-pending">
      <summary>확인 필요·미처리 법인 {pending.length.toLocaleString("ko-KR")}곳</summary>
      <div className="cash-table-scroll" role="region" tabIndex={0} aria-label="확인 필요와 미처리 법인 표">
        <table>
          <thead><tr><th scope="col">법인명</th><th scope="col">상태와 단계</th><th scope="col">이유와 원문 후보</th></tr></thead>
          <tbody>{pending.map(item => <tr key={item.code}>
            <th scope="row">{item.name}</th>
            <td>{item.status === "needs_review" ? "확인 필요" : "미처리"} · {item.stage}</td>
            <td>{item.reason}
              {item.candidateReceipts.length > 0 && <details><summary>원문 후보 {item.candidateReceipts.length}건</summary>
                <ul>{item.candidateReceipts.map(receipt => <li key={receipt}>
                  <a href={`https://dart.fss.or.kr/dsaf001/main.do?rcpNo=${receipt}`} target="_blank" rel="noreferrer">접수번호 {receipt} ↗</a>
                </li>)}</ul>
              </details>}
            </td>
          </tr>)}</tbody>
        </table>
      </div>
    </details>}
  </div>;
}
