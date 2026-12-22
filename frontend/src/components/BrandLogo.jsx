import headerImg from "../img/header.jpg";

export default function BrandLogo() {
  return (
    <div className="brand" role="img" aria-label="Am I the Asshole">
      <img className="brand-img" src={headerImg} alt="" />
    </div>
  );
}
